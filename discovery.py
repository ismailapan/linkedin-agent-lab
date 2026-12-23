"""Yapim sirasi 3. adim: kesif modu icin arama ve kart ayristirma (sadece OKUR, hicbir seye tiklamaz).

search_companies: LinkedIn sirket aramasinin ILK sayfasindaki kartlari okur ve ayristirir.
match_by_name   : komutta adi verilen sirketi kartlar arasinda kodla eslestirir (ad birebir ayniysa).
Birebir eslesme yoksa secimi model yapar (agent.py), kod da secilen adresin bu aramada
gercekten gorulup gorulmedigini denetler.
"""
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from pydantic import BaseModel, Field

from actions import LinkedInUyari, _wait_for, company_root
from browser_tools import _auth_wall, _goto, _log, session
from planner import COMPANY_LABELS, Checked

MAX_CARDS = 10           # ilk sayfa
SEARCH_WAIT_MS = 8000
MAX_COMPANIES = 5        # komut basina en fazla sirket (Q4/Q10)
SETTINGS_FILE = Path(__file__).with_name("kesif_ayarlari.json")
SEARCH_BASE = "https://www.linkedin.com/search/results/companies/"
FILTER_KEYS = ("keywords", "companyHqGeo", "industryCompanyVertical", "companySize")


def load_settings() -> dict:
    return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))


def settings_for_prompt(settings: dict) -> str:
    """Modele sadece anahtar ve okunur ad gider; kimlik numaralari gitmez."""
    lines = ["konumlar:"] + [f"  {k}: {v['ad']}" for k, v in settings.get("konumlar", {}).items()]
    lines += ["sektorler:"] + [f"  {k}: {v['ad']}" for k, v in settings.get("sektorler", {}).items()]
    return "\n".join(lines)

# Kartlar: her /company/ linki icin en yakin liste ogesi. Yan sutun (aside) atlanir.
COMPANY_CARDS_JS = r"""
(maxCards) => {
  const root = document.querySelector('main') || document.body;
  const short = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const seen = new Set(), cards = [];
  for (const a of root.querySelectorAll('a[href*="/company/"]')) {
    const url = a.href.split(/[?#]/)[0];
    const key = url.replace(/\/$/, '');
    if (seen.has(key) || a.closest('aside')) continue;
    let card = a.closest('li,[role=listitem]');
    if (!card) { card = a; for (let i = 0; i < 8 && card.parentElement && card.innerText.length < 60; i++) card = card.parentElement; }
    seen.add(key);
    const lines = card.innerText.split('\n').map(l => short(l, 200)).filter(Boolean).slice(0, 14);
    const buttons = [...card.querySelectorAll('button,[role=button]')].slice(0, 4)
      .map(b => ({ text: short(b.innerText, 40), label: short(b.getAttribute('aria-label'), 160) }));
    cards.push({ url, lines, buttons });
    if (cards.length >= maxCards) break;
  }
  return cards;
}
"""

FOLLOW_LINE_RX = re.compile(r"^\s*(Takip Et|Follow|Takip ediliyor|Following)\s*$")
FOLLOWERS_RX = re.compile(r"([\d.,]+)\s*(B|Mn|M|K)?\s*(takipçi|followers?)\b", re.I)
SOCIAL_RX = re.compile(r"bu sayfayı takip ediyor|follows? this page|burada çalışıyor|work here", re.I)
LEGAL_RX = re.compile(r"\b(a\.?\s?ş\.?|ltd\.?|şti\.?|inc\.?|llc|gmbh|corp\.?|co\.?)(?=\s|$)", re.I)


@dataclass
class CompanyCard:
    no: int                      # aramadaki sirasi (1'den)
    name: str
    url: str                     # https://www.linkedin.com/company/<ad>/
    industry: str = ""
    location: str = ""
    followers_text: str = ""     # "1,4 B takipçi"
    followers: int | None = None
    following: str | None = None   # "takip ediliyor" | "takip edilmiyor" | None
    about: str = ""              # kisa aciklama (modele sadece secim icin)

    def summary(self) -> str:
        parts = [self.name, self.industry, f"merkez: {self.location}" if self.location else "", self.followers_text]
        return " | ".join(p for p in parts if p)


def parse_count(text: str) -> int | None:
    """'29.781.110 takipçi' -> 29781110, '1,4 B followers' -> 1400, '2,3 Mn' -> 2300000."""
    m = FOLLOWERS_RX.search(text)
    if not m:
        return None
    num, unit = m.group(1), (m.group(2) or "").upper()
    if unit:   # Turkce "1,4 B" (virgul ondalik) ya da Ingilizce "1.4K" (nokta ondalik)
        value = float(num.replace(".", "").replace(",", ".") if "," in num else num)
        return int(value * {"B": 1_000, "K": 1_000, "M": 1_000_000, "MN": 1_000_000}[unit])
    digits = num.replace(".", "").replace(",", "")
    return int(digits) if digits.isdigit() else None


def parse_card(no: int, raw: dict) -> CompanyCard | None:
    """Ham karti ayristirir. Satir sirasi (denetimde goruldu): ad / sektor / merkez / Takip Et /
    aciklama... / '[X bu sayfayı takip ediyor · ]N takipçi'. Kisilere ait sosyal satirlar atilir."""
    try:
        url = company_root(raw.get("url", ""))
    except ValueError:
        return None
    lines = [l for l in raw.get("lines", []) if l.strip()]
    if not lines:
        return None
    card = CompanyCard(no=no, name=lines[0].strip(), url=url)
    rest = lines[1:]
    btn = next((i for i, l in enumerate(rest) if FOLLOW_LINE_RX.match(l)), None)
    meta = rest[:btn] if btn is not None else rest[:2]
    after = rest[btn + 1:] if btn is not None else rest[2:]
    meta = [m for m in meta if not FOLLOWERS_RX.search(m) and not SOCIAL_RX.search(m)]
    card.industry = meta[0] if meta else ""
    card.location = meta[1] if len(meta) > 1 else ""
    about = []
    for line in after:
        if FOLLOWERS_RX.search(line):
            part = line.split("·")[-1].strip()          # "İsmail bu sayfayı takip ediyor · 592.284 takipçi"
            card.followers_text, card.followers = part, parse_count(part)
        elif not SOCIAL_RX.search(line):
            about.append(line)
    card.about = " ".join(about)[:300]
    for b in raw.get("buttons", []):
        t, label = b.get("text", ""), b.get("label", "")
        if re.match(r"^\s*(Takip ediliyor|Following)\b", f"{t} {label}".strip()):
            card.following = "takip ediliyor"
        elif FOLLOW_LINE_RX.match(t) and card.following is None:
            card.following = "takip edilmiyor"
    return card


def search_filters(url: str) -> dict:
    """Arama adresindeki filtreler: {'companyHqGeo': '["102424322"]', ...} (keywords dahil)."""
    query = parse_qs(urlsplit(url).query)
    return {k: query[k][0] for k in FILTER_KEYS if k in query}


def build_search_url(keywords: str = "", filters: dict | None = None) -> str:
    """filters: {'companyHqGeo': ['102424322'], 'companySize': ['G','H','I'], ...} -> LinkedIn arama adresi."""
    params = {}
    if keywords:
        params["keywords"] = " ".join(keywords.split())[:80]
    for key, values in (filters or {}).items():
        if values:
            params[key] = json.dumps(list(values), separators=(",", ":"))
    if filters:
        params["origin"] = "FACETED_SEARCH"
    return SEARCH_BASE + "?" + urlencode(params, quote_via=quote)


async def search_companies(page, keywords: str = "", filters: dict | None = None) -> list[CompanyCard]:
    """Sirket aramasi (ilk sayfa). Giris sayfasinda LinkedInUyari; LinkedIn filtreleri degistirirse ya da sayfa
    acilmazsa RuntimeError (arama genisletilmez, Q6)."""
    session.page = page
    keywords = " ".join(keywords.split())[:80]
    if not keywords and not filters:
        raise ValueError("Arama kelimesi ve filtre bos.")
    url = build_search_url(keywords, filters)
    log_args = {"keywords": keywords, **({"filtreler": filters} if filters else {})}
    problem = await _goto(url, 1500)
    if _auth_wall(page.url):
        raise LinkedInUyari(f"LinkedIn giris/dogrulama sayfasi gosterdi ({page.url.split('?')[0]}). Elle kontrol et.")
    if problem:
        _log("search_companies", log_args, problem)
        raise RuntimeError(problem)
    want, got = search_filters(url), search_filters(page.url)
    if filters and want != got:
        msg = f"LinkedIn arama filtrelerini degistirdi (istenen {want}, acilan {got}); sonuclar kullanilmadi."
        _log("search_companies", log_args, msg)
        raise RuntimeError(msg)

    async def has_cards():
        return await page.locator('main a[href*="/company/"]').count() > 0
    await _wait_for({"kart": has_cards}, timeout_ms=SEARCH_WAIT_MS)   # sonuc yoksa bos liste doner
    for _ in range(2):   # ilk sayfanin geri kalani gec yuklenir
        await page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
        await page.wait_for_timeout(800)
    raw = await page.evaluate(COMPANY_CARDS_JS, MAX_CARDS)
    cards = [c for c in (parse_card(i, r) for i, r in enumerate(raw, 1)) if c]
    for i, c in enumerate(cards, 1):
        c.no = i
    _log("search_companies", log_args, f"{len(cards)} kart: " + ", ".join(c.name for c in cards))
    return cards


def norm_name(name: str) -> str:
    """Karsilastirma icin: buyuk/kucuk harf, Turkce karakter, noktalama ve sirket turu ekleri (A.Ş., Ltd.) yok sayilir."""
    s = name.replace("İ", "i").replace("I", "ı").lower()
    s = LEGAL_RX.sub(" ", s)
    s = unicodedata.normalize("NFKD", s.replace("ı", "i"))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^\w\s]", " ", s)
    return " ".join(s.split())


def match_by_name(name: str, cards: list[CompanyCard]) -> list[CompanyCard]:
    """Adi birebir (normalize edilmis hali) ayni olan kartlar."""
    want = norm_name(name)
    return [c for c in cards if want and norm_name(c.name) == want]


def cards_for_model(cards: list[CompanyCard], exact: list[CompanyCard] = ()) -> str:
    """Secim icin modele giden kart listesi (sosyal satirlar zaten atildi). Adi birebir ayni olanlar isaretli."""
    marked = {c.no for c in exact}
    return "\n".join(f"{c.no}. {'[ad birebir ayni] ' if c.no in marked else ''}{c.summary()}\n   {c.about[:200]}"
                     for c in cards)


@dataclass
class Choice:
    """Eslestirme sonucu. card None ise secimi kullanici yapar (belirsiz)."""
    card: CompanyCard | None
    how: str                         # plan ekraninda "Eşleşme" satiri
    candidates: list[CompanyCard]    # belirsizse secenekler, degilse aramadaki digerleri (en fazla 5)
    suggested: int | None = None     # modelin onerdigi kart numarasi (belirsizde isaret icin)

    @property
    def ambiguous(self) -> bool:
        return self.card is None


def decide(cards: list[CompanyCard], exact: list[CompanyCard], sel: "Secim | None") -> Choice | None:
    """Kartlar + birebir eslesenler + modelin secimi -> Choice. Hic aday yoksa None.
    Kurallar (Q29/Q30): tek birebir eslesme -> kod secer. Model emin ve ayni adli birden cok sayfa yoksa ->
    model secer. Diger her durumda (model emin degil, ayni adli birden cok sayfa) secimi kullanici yapar."""
    if len(exact) == 1:
        card = exact[0]
        return Choice(card, "ad birebir aynı (kod eşleştirdi)", [c for c in cards if c is not card][:5])
    picked = next((c for c in cards if sel is not None and sel.secim == c.no), None)   # sadece bu aramadaki kartlar
    reason = sel.gerekce.strip().rstrip(".") if sel and sel.gerekce else ""
    if picked is not None and sel.emin and not exact:
        return Choice(picked, f"ad birebir eşleşmedi; model seçti: {reason}", [c for c in cards if c is not picked][:5])
    if picked is None and not exact:
        return None
    keep = {c.no for c in exact} | ({picked.no} if picked else set())
    for c in cards:                       # aramadaki sirayla en fazla 5 aday; birebir eslesenler ve model onerisi dahil
        if len(keep) >= 5:
            break
        keep.add(c.no)
    candidates = [c for c in cards if c.no in keep][:max(5, len(keep))]
    head = f"aynı adlı {len(exact)} sayfa var" if len(exact) > 1 else "ad birebir eşleşmedi"
    tail = f"; model önerisi {picked.no} ({reason})" if picked else (f"; model seçemedi ({reason})" if reason else "")
    return Choice(None, f"BELİRSİZ: {head}{tail}. Seçimi sen yap.", candidates, picked.no if picked else None)


def card_record(card: CompanyCard) -> dict:
    """runs.jsonl icin kisa kayit (herkese acik sirket bilgisi)."""
    d = asdict(card)
    d.pop("about", None)
    return d


# ---------------------------------------------------------------- model ciktilari

class Hedef(BaseModel):
    """Komuttan cikarilan hedef tanimi. Kod tekrar denetler; arama ve adresler kodda."""
    tur: Literal["adi_verilen_sirket", "olcute_gore_sirket", "diger"] = Field(
        description="Hedef turu; desteklenmeyen her sey 'diger'")
    sirket_adi: str | None = Field(default=None, description="Sadece adi_verilen_sirket icin: sirketin yalin adi")
    sayi: int | None = Field(default=None, description="olcute_gore_sirket: komutta istenen sirket sayisi; yoksa null")
    konum: str | None = Field(default=None, description="olcute_gore_sirket: komuttaki yer adi, yalin (Istanbul); yoksa null")
    konum_anahtari: str | None = Field(default=None, description="Ayar listesindeki konum anahtari; listede yoksa null")
    sektor: str | None = Field(default=None, description="olcute_gore_sirket: komuttaki sektor ifadesi; yoksa null")
    sektor_anahtari: str | None = Field(default=None, description="Ayar listesindeki sektor anahtari; listede yoksa null")
    buyuk: bool = Field(default=False, description="Komut 'buyuk' sirket istiyorsa true")
    anahtar_kelime: str | None = Field(default=None, description="Sadece sektor disi ozel bir kavram icin arama kelimesi")
    islemler: list[Literal["follow", "like", "connect", "message"]] = Field(
        default_factory=list, description="Komutta acikca istenen islemler")
    anlasilan: str = Field(description="Komuttan ne anladigin, tek kisa cumle (Turkce)")
    notlar: list[str] = Field(default_factory=list, description="Yapilamayacak istekler ve nedenleri")


class Secim(BaseModel):
    secim: int | None = Field(description="Secilen kartin numarasi; hicbiri uygun degilse null")
    emin: bool = Field(description="Secimden emin misin")
    gerekce: str = Field(description="Tek kisa cumle (Turkce)")


def _card_line(c: CompanyCard) -> str:
    return (f"{c.no}. {c.name} | {c.industry or '-'} | merkez: {c.location or '-'} | {c.followers_text or '-'}"
            f" | {c.following or 'takip durumu okunamadı'}")


def format_discovery(choice: Choice, understood: str, checked: Checked, dry_run: bool) -> str:
    lines = ["", "=" * 60, "PLAN (kesif)", "=" * 60, f"Anlaşılan: {understood.strip() or '-'}"]
    card = choice.card
    if card is not None:
        lines += [f"Şirket   : {card.name} ({card.following or 'takip durumu okunamadı'})",
                  f"           {card.industry or '-'} | merkez: {card.location or '-'} | {card.followers_text or '-'}",
                  f"           {card.url}",
                  f"Eşleşme  : {choice.how}"]
        if choice.candidates:
            lines.append("Aramadaki diğerleri (numara yazarak bunlardan birine geçebilirsin):")
            lines += [f"  {_card_line(c)}" for c in choice.candidates]
    else:
        lines += [f"Eşleşme  : {choice.how}", "Adaylar  :"]
        for c in choice.candidates:
            mark = "  <- model önerisi" if c.no == choice.suggested else ""
            lines += [f"  {_card_line(c)}{mark}", f"     {c.url}"]
    if checked.steps:
        lines.append("Yapılacaklar:")
        label = (lambda s: COMPANY_LABELS[s]) if card is not None else (lambda s: "Seçtiğin şirket sayfasını takip et")
        lines += [f"  {i}. {label(s)}" for i, s in enumerate(checked.steps, 1)]
    else:
        lines.append("Yapılacaklar: yok")
    for title, items in (("Yapılmayacaklar", checked.dropped), ("Notlar", checked.notes)):
        if items:
            lines.append(f"{title}:")
            lines += [f"  - {x}" for x in items]
    lines.append(f"Mod      : {'PROVA (son tıklamalar yapılmaz)' if dry_run else 'GERÇEK'}")
    lines.append("=" * 60)
    return "\n".join(lines)


class ElenenKart(BaseModel):
    no: int = Field(description="Kart numarasi")
    neden: str = Field(description="Kisa neden (Turkce)")


class Eleme(BaseModel):
    elenenler: list[ElenenKart] = Field(default_factory=list, description="Olcute acikca uymayan kartlar")


# ---------------------------------------------------------------- olcute gore sirket bulma

@dataclass
class Criteria:
    """Kodun denetiminden gecmis arama tanimi."""
    count: int
    keywords: str = ""
    filters: dict = field(default_factory=dict)
    location_tokens: list[str] = field(default_factory=list)   # merkez satirinda aranacaklar (Q27)
    location_name: str = ""
    described: list[str] = field(default_factory=list)          # plan ekraninda "Arama" satirlari
    notes: list[str] = field(default_factory=list)


def build_criteria(hedef: Hedef, settings: dict) -> Criteria:
    """Modelin hedef tanimini ayar dosyasina gore filtrelere cevirir. Model kimlik uretemez: sadece ayar
    anahtari secer; listede olmayan konum/sektor anahtar kelimeyle aranir ve plana not dusulur (Q25)."""
    default = int(settings.get("varsayilan_sirket_sayisi", 3))
    notes = []
    if hedef.sayi is None or hedef.sayi < 1:
        count = default
        notes.append(f"Sayı belirtilmedi; {default} şirket seçildi.")
    else:
        count = min(hedef.sayi, MAX_COMPANIES)
        if hedef.sayi > MAX_COMPANIES:
            notes.append(f"Komut başına en fazla {MAX_COMPANIES} şirket; {hedef.sayi} yerine {MAX_COMPANIES} seçildi.")
    c = Criteria(count=count, notes=notes)
    words = []
    konumlar, sektorler = settings.get("konumlar", {}), settings.get("sektorler", {})
    loc = (hedef.konum or "").strip()
    if hedef.konum_anahtari in konumlar:
        k = konumlar[hedef.konum_anahtari]
        c.filters["companyHqGeo"] = [k["geo"]]
        c.location_tokens = [norm_name(t) for t in k.get("eslesme", [])]
        c.location_name = k["ad"]
        c.described.append(f"Konum filtresi: {k['ad']} (şirketin o konumda ofisi olması yeterli)")
    elif loc:
        words.append(loc)
        c.location_tokens = [norm_name(loc)]
        c.location_name = loc
        c.described.append(f"Konum: {loc} (filtre listesinde yok; kelimeyle arandı, kart merkezi kodla süzülür)")
        c.notes.append(f"'{loc}' konum filtre listesinde yok; anahtar kelimeyle arandı.")
    sec = (hedef.sektor or "").strip()
    if hedef.sektor_anahtari in sektorler:
        k = sektorler[hedef.sektor_anahtari]
        c.filters["industryCompanyVertical"] = list(k["kimlikler"])
        c.described.append(f"Sektör filtresi: {k['ad']}")
    elif sec:
        words.append(sec)
        c.described.append(f"Sektör: {sec} (filtre listesinde yok; kelimeyle arandı)")
        c.notes.append(f"'{sec}' sektör filtre listesinde yok; anahtar kelimeyle arandı.")
    if hedef.buyuk:
        k = settings.get("buyukluk", {}).get("buyuk")
        if k:
            c.filters["companySize"] = list(k["kodlar"])
            c.described.append(f"Büyüklük filtresi: {k['ad']}")
    if hedef.anahtar_kelime and hedef.anahtar_kelime.strip():
        words.insert(0, hedef.anahtar_kelime.strip())
    unique, seen = [], set()   # model ayni kavrami hem sektor hem anahtar kelime olarak verebilir
    for w in words:
        if norm_name(w) not in seen:
            seen.add(norm_name(w))
            unique.append(w)
    c.keywords = " ".join(" ".join(unique).split())[:80]
    if c.keywords:
        c.described.append(f"Arama kelimesi: {c.keywords}")
    return c


def location_match(card: CompanyCard, tokens: list[str]) -> bool:
    loc = norm_name(card.location)
    return bool(tokens) and any(t and t in loc for t in tokens)


@dataclass
class Selection:
    picked: list[CompanyCard]                 # takip edilecekler (sira = plan numarasi)
    skipped_following: list[CompanyCard]      # zaten takip edilenler (atlandi)
    excluded: list[tuple[CompanyCard, str]]   # model eledi (neden)
    outside: list[CompanyCard]                # merkezi baska yerde olan secilenler (planda isaretlenir)
    filtered_out: list[CompanyCard]           # konum filtrede yokken merkez eslesmedigi icin atilanlar


def select_companies(cards: list[CompanyCard], criteria: Criteria, eleme: Eleme | None, limit: int) -> Selection:
    """Q11/Q27 kurallari: model elediklerini cikar; zaten takip edilenleri atla; merkezi konumla eslesenler once
    (takipciye gore), digerleri sadece yetmezse. Konum filtre listesinde yoksa merkez eslesmeyenler atilir (Q25)."""
    numbers = {c.no for c in cards}
    reasons = {e.no: e.neden.strip() for e in (eleme.elenenler if eleme else []) if e.no in numbers}
    excluded = [(c, reasons[c.no]) for c in cards if c.no in reasons]
    rest = [c for c in cards if c.no not in reasons]
    skipped = [c for c in rest if c.following == "takip ediliyor"]
    rest = [c for c in rest if c.following != "takip ediliyor"]
    by_followers = lambda c: -(c.followers or 0)
    filtered_out = []
    if criteria.location_tokens:
        home = sorted([c for c in rest if location_match(c, criteria.location_tokens)], key=by_followers)
        away = sorted([c for c in rest if not location_match(c, criteria.location_tokens)], key=by_followers)
        if "companyHqGeo" not in criteria.filters:   # kelimeyle arandi: merkez eslesmeyen kart konum disidir
            filtered_out, away = away, []
        ordered = home + away
    else:
        ordered = sorted(rest, key=by_followers)
    picked = ordered[:min(limit, criteria.count)]
    outside = [c for c in picked if criteria.location_tokens and not location_match(c, criteria.location_tokens)]
    return Selection(picked, skipped, excluded, outside, filtered_out)


def parse_exclusions(answer: str, size: int) -> set[int] | None:
    """'2,4 hariç' -> {2, 4}. Bicim yanlissa ya da numara listede yoksa None."""
    m = re.fullmatch(r"\s*(\d+(?:\s*,\s*\d+)*)\s*(hariç|haric)\s*", answer.lower())
    if not m:
        return None
    nums = {int(x) for x in re.findall(r"\d+", m.group(1))}
    return nums if nums and all(1 <= n <= size for n in nums) else None


def format_criteria_plan(understood: str, criteria: Criteria, total: int, sel: Selection, dropped: list[str],
                         notes: list[str], dry_run: bool) -> str:
    lines = ["", "=" * 60, "PLAN (kesif: olcute gore sirket)", "=" * 60, f"Anlaşılan: {understood.strip() or '-'}",
             "Arama    : tek şirket araması, yalnızca ilk sayfa"]
    lines += [f"  - {d}" for d in criteria.described]
    lines.append(f"Bulunan  : {total} kart; istenen {criteria.count}, seçilen {len(sel.picked)}")
    if sel.picked:
        lines.append("Takip edilecek şirketler:")
        for i, c in enumerate(sel.picked, 1):
            flag = f"  <- merkez {criteria.location_name} değil" if c in sel.outside else ""
            lines += [f"  {i}. {c.name} | {c.industry or '-'} | merkez: {c.location or '-'} | {c.followers_text or '-'}{flag}",
                      f"     {c.url}"]
    else:
        lines.append("Takip edilecek şirketler: yok")
    if sel.skipped_following:
        lines.append("Atlananlar (zaten takip ediliyor): " + "; ".join(c.name for c in sel.skipped_following))
    if sel.excluded:
        lines.append("Elenenler (ölçüte uymuyor):")
        lines += [f"  - {c.name}: {why}" for c, why in sel.excluded]
    if sel.filtered_out:
        lines.append(f"Merkezi {criteria.location_name} olmayanlar (atıldı): " + "; ".join(
            f"{c.name} ({c.location or '-'})" for c in sel.filtered_out[:6]))
    for title, items in (("Yapılmayacaklar", dropped), ("Notlar", notes)):
        if items:
            lines.append(f"{title}:")
            lines += [f"  - {x}" for x in items]
    lines.append(f"Mod      : {'PROVA (son tıklamalar yapılmaz)' if dry_run else 'GERÇEK'}")
    lines.append("=" * 60)
    return "\n".join(lines)
