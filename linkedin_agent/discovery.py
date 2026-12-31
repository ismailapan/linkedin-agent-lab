"""Yapim sirasi 3. adim: kesif modu icin arama ve kart ayristirma. Hicbir takip/baglanti dugmesine tiklamaz.

search_companies: LinkedIn sirket aramasinin ILK sayfasindaki kartlari okur ve ayristirir.
match_by_name   : komutta adi verilen sirketi kartlar arasinda kodla eslestirir (ad birebir ayniysa).
Birebir eslesme yoksa secimi model yapar (agent.py), kod da secilen adresin bu aramada
gercekten gorulup gorulmedigini denetler.
resolve_filter  : ayarda olmayan konum/sektorun LinkedIn kimligini arama sayfasindaki filtre kutusundan
                  ogrenir (Q31). Sadece arama sayfasinin filtre ogelerine dokunur.
"""
import json
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from pydantic import BaseModel, Field, create_model

from .actions import LinkedInUyari, _wait_for, company_root
from .browser_tools import _auth_wall, _goto, _log, session
from .limits import MAX_PER_COMMAND
from .planner import COMPANY_LABELS, Checked

MAX_CARDS = 10           # ilk sayfa
SEARCH_WAIT_MS = 8000
MAX_COMPANIES = MAX_PER_COMMAND        # komut basina en fazla sirket (config/limitler.json)
SETTINGS_FILE = Path(__file__).resolve().parent.parent / "config" / "kesif_ayarlari.json"
SEARCH_BASE = "https://www.linkedin.com/search/results/companies/"
FILTER_KEYS = ("keywords", "companyHqGeo", "industryCompanyVertical", "companySize")


def load_settings() -> dict:
    return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))


def save_settings(settings: dict):
    """Ayar dosyasini once gecici dosyaya yazar, sonra yerine koyar (yarim kalmis dosya olmaz)."""
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(SETTINGS_FILE)


def settings_key(phrase: str) -> str:
    """Kullanicinin ifadesinden ayar anahtari (Q38): 'Ankara' -> 'ankara', 'Mobil Oyun' -> 'mobil oyun'."""
    return norm_name(phrase)[:40]


SECTOR_SPLIT_RX = re.compile(r"\s*\|\s*|\s+(?:ya\s+da|veya|yahut)\s+", re.I)
MAX_SECTOR_PHRASES = 3   # "toptan satış ya da perakende": komut basina en fazla ayri sektor


def split_sectors(text: str | None) -> list[str]:
    """'toptan satış ya da perakende' / 'tekstil | gıda' -> ayri sektor ifadeleri (tekrarsiz). "ve" bolmez:
    LinkedIn sektor adlarinda geciyor ("İthalat ve İhracat")."""
    parts = {}
    for p in SECTOR_SPLIT_RX.split(" ".join((text or "").split())):
        p = p.strip(" ,;")[:60]
        if settings_key(p):
            parts.setdefault(settings_key(p), p)
    return list(parts.values())


def narrower_key(phrase: str, key: str) -> bool:
    """Kayitli anahtar ifadeyle baslayip ona kelime ekliyor: ifadenin yalnizca bir alt dalidir ('toptan satis' ya da
    'toptancı' -> 'toptan satis ithalat ve ihracat'). Boyle bir kayit kullanilmaz, ifade LinkedIn'den ogrenilir."""
    p, k = settings_key(phrase).split(), settings_key(key).split()
    same = lambda a, b: a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))   # toptanci ~ toptan
    return bool(p) and len(p) < len(k) and all(same(a, b) for a, b in zip(p, k))


def _plain(text: str) -> str:
    """Harf harf sadelestirme; uzunluk DEGISMEZ (user_spelling konumlari kullanir)."""
    return "".join((unicodedata.normalize("NFKD", {"İ": "i", "I": "i", "ı": "i"}.get(ch, ch.lower())) or ch)[0] for ch in text)


def user_spelling(command: str, phrase: str | None) -> str | None:
    """Model 'toptan satis' gibi Turkce harfsiz yazabiliyor; filtre kutusuna kullanicinin yazdigi hali gitsin."""
    want = _plain(" ".join((phrase or "").split()))
    if not want:
        return phrase
    text = unicodedata.normalize("NFC", " ".join(command.split()))
    m = re.search(r"(?<!\w)" + re.escape(want), _plain(text))
    return text[m.start():m.end()] if m else phrase


def wants_biggest(command: str) -> bool:
    """Komut 'en büyük' diyor mu (sira istegi; yalniz 'büyük' 1.001+ sinirinda kalir)."""
    return bool(re.search(r"(?<!\w)en\s+buyuk", _plain(command)))


def settings_for_prompt(settings: dict) -> str:
    """Modele sadece anahtar ve okunur ad gider; kimlik numaralari gitmez."""
    lines = ["konumlar:"] + [f"  {k}: {v['ad']}" for k, v in settings.get("konumlar", {}).items()]
    lines += ["sektorler:"] + [f"  {k}: {v['ad']}" for k, v in settings.get("sektorler", {}).items()]
    lines += ["roller:"] + [f"  {k}: {v['ad']}" for k, v in settings.get("roller", {}).items()]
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
PARENT_RX = re.compile(r"^\s*(Sayfa|Page)\s*:\s*(.+?)\s*$", re.I)     # "Sayfa: LinkedIn" = baska sirketin alt sayfasi
WEBSITE_RX = re.compile(r"^\s*(Web sitesini ziyaret et|Visit website)\s*$", re.I)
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
    parent: str = ""             # "Sayfa: X" satiri varsa X: bu kart X'in alt (vitrin) sayfasi (Q36)
    size: str = ""               # "en buyuk N" aramasinda bulundugu calisan kademesi ("501–1.000 çalışan")
    band: int = 0                # o kademenin sirasi (0 = en buyuk)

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
    meta = [m for m in meta if not FOLLOWERS_RX.search(m) and not SOCIAL_RX.search(m)
            and not PARENT_RX.match(m) and not WEBSITE_RX.match(m)]
    card.industry = meta[0] if meta else ""
    card.location = meta[1] if len(meta) > 1 else ""
    about = []
    for line in after:
        if FOLLOWERS_RX.search(line):
            part = line.split("·")[-1].strip()          # "İsmail bu sayfayı takip ediyor · 592.284 takipçi"
            card.followers_text, card.followers = part, parse_count(part)
        elif PARENT_RX.match(line):
            card.parent = PARENT_RX.match(line).group(2)
        elif WEBSITE_RX.match(line):
            continue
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


class FilterChanged(RuntimeError):
    """LinkedIn arama filtrelerini degistirdi: istenen ve acilan filtreler (kayitli kimlik eskimis olabilir)."""
    def __init__(self, msg: str, want: dict, got: dict):
        super().__init__(msg)
        self.want, self.got = want, got

    @property
    def changed(self) -> set[str]:
        return {k for k in set(self.want) | set(self.got) if self.want.get(k) != self.got.get(k)}

    def kept(self, param: str) -> set[str]:
        """LinkedIn'in adreste biraktigi kimlikler."""
        try:
            return {str(x) for x in json.loads(self.got.get(param) or "[]")}
        except (ValueError, TypeError):
            return set()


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
        raise FilterChanged(msg, want, got)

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


# ---------------------------------------------------------------- filtre kutusu (Q31/Q35)
# Denetimde goruldu (2026-12-24): "Konum"/"Sektör" dugmesi -> yazi kutusu ("Konum ekleyin") -> [role=option]
# onerileri. Oneriye tiklayinca liste kapanir, yazi silinir, secilen kutuda isaretli kalir; ifade yeniden
# yazilinca secilmis olan da listede gorunur (ona tekrar tiklanmaz: secimi kaldirabilir). "Sonuçları göster"
# bir BAGLANTI; href'inde filtre yok, kimlik tiklamadan SONRA sayfa adresinde gorunur.

FILTER_CHIP = {"konum": re.compile(r"^\s*(Konum|Konumlar|Locations?)\s*$"),
               "sektor": re.compile(r"^\s*(Sektör|Sektörler|Industry|Industries)\s*$")}
FILTER_PARAM = {"konum": "companyHqGeo", "sektor": "industryCompanyVertical"}
APPLY_RX = re.compile(r"^\s*(Sonuçları göster|Show results)", re.I)   # alt bilgideki "uygulamasını" eslesmesin
BOX_INPUT = "input[type=text], input:not([type]), input[role=combobox], [role=combobox] input"
OUTSIDE_FILTERS = "header, footer, aside"   # ust menu arama kutusu, alt bilgi ve yan sutun ASLA kullanilmaz
MAX_SECTORS = 3


def _fold(text: str) -> str:
    """Oneri karsilastirmasi icin: buyuk/kucuk harf ve I/İ/ı farki yok sayilir ("Istanbul" ~ "İstanbul")."""
    s = text.replace("İ", "i").replace("I", "i").lower().replace("ı", "i")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return " ".join(s.split())


def rank_suggestions(phrase: str, names: list[str]) -> list[str]:
    """Oneri sirasi: ifadeyle baslayan > bir kelimesi ifadeyle baslayan > digerleri; esitlikte LinkedIn'in sirasi."""
    want = _fold(phrase)
    def rule(name):
        f = _fold(name)
        return 0 if f.startswith(want) else 1 if any(w.startswith(want) for w in f.split()) else 2
    return sorted(names, key=lambda n: (rule(n), names.index(n)))


@dataclass
class FilterBox:
    """Filtre kutusu sonucu. ids bossa kimlik ogrenilemedi, note nedenini soyler (Q32 yedegi cagirana kalir)."""
    kind: str                                    # "konum" | "sektor"
    phrase: str
    suggestions: list[str] = field(default_factory=list)
    chosen: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)
    note: str = ""

    def record(self) -> dict:
        return {"tur": self.kind, "ifade": self.phrase, "oneriler": self.suggestions[:10], "secilen": self.chosen,
                "kimlikler": self.ids, **({"not": self.note} if self.note else {})}


async def _first_visible(loc, limit: int = 15):
    for i in range(min(await loc.count(), limit)):
        el = loc.nth(i)
        if await el.is_visible() and not await el.evaluate(f"e => !!e.closest('{OUTSIDE_FILTERS}')"):
            return el
    return None


async def _visible_options(page) -> list[tuple]:
    options, out = page.locator("[role=option]"), []
    for i in range(min(await options.count(), 15)):
        o = options.nth(i)
        if await o.is_visible():
            text = " ".join((await o.inner_text()).split())
            if text:
                out.append((o, text))
    return out


async def _type_phrase(page, box, phrase: str) -> list[tuple]:
    """Kutuyu temizler, ifadeyi tus tus yazar (oneri listesi tus olaylariyla aciliyor), onerileri bekler."""
    await box.click(timeout=5000)
    await box.fill("")
    await box.press_sequentially(phrase, delay=120)
    async def has_options():
        return bool(await _visible_options(page))
    await _wait_for({"oneri": has_options}, timeout_ms=4000)
    await page.wait_for_timeout(500)     # liste parca parca dolabiliyor
    return await _visible_options(page)


async def _open_box(page, kind: str, phrase: str):
    """Bos sirket aramasini acar, filtre dugmesine tiklar, kutuya ifadeyi yazar. Doner: (kutu, oneriler, not)."""
    problem = await _goto(SEARCH_BASE + "?origin=FACETED_SEARCH", 1500)
    if _auth_wall(page.url):
        raise LinkedInUyari(f"LinkedIn giris/dogrulama sayfasi gosterdi ({page.url.split('?')[0]}). Elle kontrol et.")
    if problem:
        raise RuntimeError(problem)
    chips = page.locator("button, [role=button]").filter(has_text=FILTER_CHIP[kind])
    async def chip_ready():
        return await _first_visible(chips) is not None
    await _wait_for({"dugme": chip_ready}, timeout_ms=SEARCH_WAIT_MS)
    chip = await _first_visible(chips)
    if chip is None:
        return None, [], f"'{kind}' filtre düğmesi bulunamadı"
    await chip.click(timeout=5000)
    inputs = page.locator(BOX_INPUT)
    async def box_ready():
        return await _first_visible(inputs) is not None
    await _wait_for({"kutu": box_ready}, timeout_ms=5000)
    box = await _first_visible(inputs)
    if box is None:
        return None, [], "filtre yazı kutusu açılmadı"
    options = await _type_phrase(page, box, phrase)
    return box, [t for _, t in options], ""


async def _pick_and_apply(page, kind: str, phrase: str, box, targets: list[str]) -> tuple[list[str], list[str], str]:
    """Hedef onerileri sirayla secer (gerekirse ifadeyi yeniden yazar), 'Sonuçları göster'e tiklar, kimlikleri
    adresten okur. Doner: (secilenler, kimlikler, not)."""
    placeholder = await box.get_attribute("placeholder")
    picked, missed = [], []
    for n, target in enumerate(targets):
        current = await _visible_options(page)
        el = next((o for o, t in current if t == target), None)
        if el is None and n > 0:   # liste kapandi, yazi silindi: ayni kutuya yeniden yaz
            again = await _first_visible(page.get_by_placeholder(placeholder, exact=True)) if placeholder else None
            if again is not None:
                current = await _type_phrase(page, again, phrase)
                el = next((o for o, t in current if t == target), None)
        if el is None:
            missed.append(target)
            continue
        await el.click(timeout=5000)
        await page.wait_for_timeout(1200)
        picked.append(target)
    if not picked:
        return [], [], "öneri tıklanamadı"
    apply = await _first_visible(page.locator("button, a, [role=button]").filter(has_text=APPLY_RX))
    if apply is None:
        return picked, [], "'Sonuçları göster' bulunamadı"
    link = await apply.evaluate("e => e.tagName === 'A' ? e.href : null")
    if link and not urlsplit(link).path.startswith("/search/results/"):
        return picked, [], f"'Sonuçları göster' arama dışı bir adrese gidiyor ({urlsplit(link).path}); tıklanmadı"
    await apply.click(timeout=5000)
    param = FILTER_PARAM[kind]
    async def applied():
        return param in parse_qs(urlsplit(page.url).query)
    await _wait_for({"adres": applied}, timeout_ms=SEARCH_WAIT_MS)
    raw = parse_qs(urlsplit(page.url).query).get(param, [""])[0]
    try:
        ids = [str(x) for x in json.loads(raw)] if raw else []
    except ValueError:
        ids = []
    if not ids or not all(i.isdigit() for i in ids):
        return picked, [], f"adreste {param} kimliği okunamadı"
    if len(ids) != len(picked):
        return picked, [], f"{len(picked)} öneri seçildi ama adreste {len(ids)} kimlik var; kullanılmadı"
    note = f"şu öneriler seçilemedi: {', '.join(missed)}" if missed else ""
    return picked, ids, note


async def resolve_filter(page, kind: str, phrase: str, choose=None) -> FilterBox:
    """Q31/Q35: ayarda olmayan konum/sektorun kimligini LinkedIn'in filtre kutusundan ogrenir.
    Konumda kural: ifadeyle baslayan ilk oneri. Sektorde choose(oneriler) -> 1'den numaralar (model, en fazla 3).
    Kimlik bulunamazsa ids bos, note dolu doner; arama genisletilmez, yedek (Q32) cagirandadir."""
    session.page = page
    res = FilterBox(kind, phrase)
    box, res.suggestions, res.note = await _open_box(page, kind, phrase)
    if box is not None and not res.suggestions:
        res.note = f"LinkedIn '{phrase}' için {kind} önerisi vermedi"
    if res.note:
        _log("filtre_kutusu", {"tur": kind, "ifade": phrase}, res.note)
        return res
    if kind == "konum":
        targets = rank_suggestions(phrase, res.suggestions)[:1]
    else:
        # Birebir ayni adli sektor varsa yalniz o: alt dallari (ornegin ithalat/ihracat) eklenmez, modele sorulmaz
        exact = [i for i, s in enumerate(res.suggestions, 1) if _fold(s) == _fold(phrase)]
        nums = exact[:1] or (list(await choose(res.suggestions)) if choose else [1])
        targets = [res.suggestions[i - 1] for i in dict.fromkeys(nums)
                   if isinstance(i, int) and 1 <= i <= len(res.suggestions)][:MAX_SECTORS]
        if not targets:
            res.note = f"LinkedIn'in '{phrase}' önerilerinden hiçbiri komuta uygun bulunmadı"
            _log("filtre_kutusu", {"tur": kind, "ifade": phrase}, res.note)
            return res
    res.chosen, res.ids, res.note = await _pick_and_apply(page, kind, phrase, box, targets)
    if not res.ids:
        res.chosen = []
    _log("filtre_kutusu", {"tur": kind, "ifade": phrase},
         f"{res.chosen} -> {res.ids}" + (f" ({res.note})" if res.note else ""))
    return res


def learned_entry(box: FilterBox) -> tuple[str, str, dict]:
    """Ogrenilen kimligin ayar kaydi (Q38). Doner: (bolum, anahtar, kayit)."""
    key = settings_key(box.phrase)
    day = time.strftime("%Y-%m-%d")
    if box.kind == "konum":
        name = box.chosen[0]
        return "konumlar", key, {"ad": name, "geo": box.ids[0], "eslesme": [norm_name(name.split(",")[0])],
                                 "kaynak": f"LinkedIn filtre önerisi ({day})"}
    return "sektorler", key, {"ad": " + ".join(box.chosen), "kimlikler": list(box.ids),
                              "kaynak": f"LinkedIn filtre önerisi ({day})"}


def norm_name(name: str) -> str:
    """Karsilastirma icin: buyuk/kucuk harf, Turkce karakter, noktalama ve sirket turu ekleri (A.Ş., Ltd.) yok sayilir."""
    s = name.replace("İ", "i").replace("I", "ı").lower()
    s = LEGAL_RX.sub(" ", s)
    s = unicodedata.normalize("NFKD", s.replace("ı", "i"))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^\w\s]", " ", s)
    return " ".join(s.split())


def name_key(name: str) -> str:
    """norm_name'in bosluksuz hali: "Türk Traktör" = "TürkTraktör"."""
    return norm_name(name).replace(" ", "")


def match_by_name(name: str, cards: list[CompanyCard]) -> list[CompanyCard]:
    """Adi birebir (normalize edilmis hali) ayni olan kartlar. Bosluk farki da yok sayilir: ayri ve bitisik yazilan
    iki sayfa varsa ikisi de doner, boylece secimi kod degil kullanici yapar (decide)."""
    want = name_key(name)
    return [c for c in cards if want and name_key(c.name) == want]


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
    for k in ("about", "band") + (() if card.size else ("size",)):
        d.pop(k, None)
    return d


# ---------------------------------------------------------------- model ciktilari

class Hedef(BaseModel):
    """Komuttan cikarilan hedef tanimi. Kod tekrar denetler; arama ve adresler kodda."""
    tur: Literal["adi_verilen_sirket", "olcute_gore_sirket", "sirketten_kisi", "olcute_gore_sirketten_kisi",
                 "olcute_gore_kisi", "adi_verilen_kisi", "diger"] = Field(
        description="Hedef turu; desteklenmeyen her sey 'diger'")
    sirket_adi: str | None = Field(default=None, description="adi_verilen_sirket, sirketten_kisi ve adi_verilen_kisi "
                                                             "icin: sirketin yalin adi")
    kisi_adlari: list[str] = Field(default_factory=list, description="adi_verilen_kisi: kisilerin adi ve soyadi, "
                                   "Turkce eksiz, komutta gecenlerin hepsi; diger turlerde bos")
    rol: str | None = Field(default=None, description="Kisi turlerinde komutta istenen rol/unvan, yalin (CEO, CTO, "
                                                      "Data Scientist); komutta rol yoksa null")
    rol_anahtari: str | None = Field(default=None, description="Rol asagidaki 'roller' listesindeki bir anahtara "
                                                               "karsilik geliyorsa O anahtar; degilse null")
    rol_esanlamlilari: list[str] = Field(default_factory=list, description="rol_anahtari null ise rolun en fazla 3 "
                                         "esanlamlisi ya da cevirisi (unvan olarak); aksi halde bos")
    kisi_sayisi: int | None = Field(default=None, description="Sirketli kisi turlerinde SIRKET BASINA kisi sayisi "
                                    "('ikiser kisi' -> 2); olcute_gore_kisi'de toplam kisi sayisi; yoksa null")
    cogul_kisi: bool = Field(default=False, description="sirketten_kisi: komut SAYI vermeden birden fazla kisi istiyorsa "
                             "true ('kisiler', 'yoneticiler', 'calisanlar'); tek kisi ya da sayi varsa false")
    karma_komut: bool = Field(default=False, description="Komut HEM sirket sayfasini takip etmeyi HEM o sirketin "
                              "calisanlariyla islemi istiyorsa true; yalniz biri isteniyorsa false")
    sayi: int | None = Field(default=None, description="olcute_gore_sirket: komutta istenen sirket sayisi; yoksa null")
    konum: str | None = Field(default=None, description="olcute_gore_sirket: komuttaki yer adi, yalin (Istanbul); yoksa null")
    konum_anahtari: str | None = Field(default=None, description="Ayar listesindeki konum anahtari; listede yoksa null")
    sektor: str | None = Field(default=None, description="olcute_gore_sirket: komuttaki sektor/alan ifadesi; birden cok "
                               "sektor varsa ' | ' ile ayrilmis; yoksa null")
    sektor_anahtari: str | None = Field(default=None, description="Ayar listesindeki sektor anahtari; listede yoksa null")
    buyuk: bool = Field(default=False, description="Komut 'buyuk' sirket istiyorsa true")
    anahtar_kelime: str | None = Field(
        default=None, description="Sadece sektor olmayan ozel bir kavram icin arama kelimesi; yer adi ASLA degil")
    islemler: list[Literal["follow", "like", "connect", "message"]] = Field(
        default_factory=list, description="Komutta acikca istenen islemler")
    sadece_liste: bool = Field(default=False, description="Komut hicbir islem istemeden yalnizca sirketleri ya da kisileri "
                               "listelemeyi / gostermeyi / bulmayi istiyorsa true; islem varsa false")
    anlasilan: str = Field(description="Komuttan ne anladigin, tek kisa cumle (Turkce)")
    notlar: list[str] = Field(default_factory=list, description="Yapilamayacak istekler ve nedenleri")


# Modele giden surum: TUM alanlar zorunlu (bos deger null / [] / false). Varsayilanli (istege bagli) alan sayisi
# artinca API "Schema is too complex" diye reddediyor (2026-12-24 denendi); kod icinde Hedef kullanilir.
HedefIstek = create_model("Hedef", __doc__=Hedef.__doc__,
                          **{n: (f.annotation, Field(description=f.description)) for n, f in Hedef.model_fields.items()})


class SektorSecimi(BaseModel):
    secilenler: list[int] = Field(default_factory=list, description="Komuta uyan onerilerin numaralari (en fazla 3)")
    gerekce: str = Field(description="Tek kisa cumle (Turkce)")


class Secim(BaseModel):
    secim: int | None = Field(description="Secilen kartin numarasi; hicbiri uygun degilse null")
    emin: bool = Field(description="Secimden emin misin")
    gerekce: str = Field(description="Tek kisa cumle (Turkce)")


def _size(c: CompanyCard) -> str:
    return f" | {c.size}" if c.size else ""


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
class Source:
    """Aramadaki bir filtrenin nereden geldigi (eskimis kaydi bulup yenilemek icin)."""
    section: str        # "konumlar" | "sektorler"
    key: str
    phrase: str         # kullanicinin ifadesi
    ids: list[str]
    learned: bool       # bu komutta ogrenildi (kayitli degil)


@dataclass
class SectorPart:
    """Komuttaki bir sektor ifadesi. entry None ve why bos: henuz cozulmedi; why dolu: LinkedIn'de bulunamadi."""
    phrase: str
    key: str = ""
    entry: dict | None = None
    learned: bool = False
    why: str = ""


@dataclass
class Criteria:
    """Kodun denetiminden gecmis arama tanimi."""
    count: int
    keywords: str = ""
    filters: dict = field(default_factory=dict)
    location_tokens: list[str] = field(default_factory=list)   # merkez satirinda aranacaklar (Q27)
    location_name: str = ""
    described: dict = field(default_factory=dict)               # plan ekraninda "Arama" satirlari (tur -> satir)
    notes: list[str] = field(default_factory=list)
    pending: dict = field(default_factory=dict)                 # ayarda yok, filtre kutusuyla cozulecek:
                                                                # {"konum": ifade, "sektor": [ifadeler]}
    sources: dict = field(default_factory=dict)                 # filtre parametresi -> [Source]
    sectors: list[SectorPart] = field(default_factory=list)     # komuttaki sektorler ("ya da" ile birden cok olabilir)
    searches: int = 1                                           # yapilan sirket aramasi sayisi (calisan kademeleri)
    new_entries: list = field(default_factory=list)             # onayda ayara yazilacak (bolum, anahtar, kayit)
    generic: set = field(default_factory=set)                   # adi yalnizca bunlardan biri olan kart elenir (Q33)
    words: list[str] = field(default_factory=list)              # arama kelimesi adaylari (yer adi ASLA girmez)
    listing: bool = False                                       # listeleme: onay yok, ogrenilen filtre kaydedilmez

    def lines(self) -> list[str]:
        out = list(self.described.values())
        return [d.replace("; onaylarsan kaydedilir", "") for d in out] if self.listing else out

    def search_line(self) -> str:
        return "Arama    : " + ("tek şirket araması, yalnızca ilk sayfa" if self.searches == 1 else
                                f"{self.searches} şirket araması (çalışan sayısı kademeleri), hepsinde yalnızca ilk sayfa")


def use_location(c: Criteria, key: str, entry: dict, learned: bool):
    c.filters["companyHqGeo"] = [entry["geo"]]
    c.location_tokens = [norm_name(t) for t in entry.get("eslesme", [])] or [norm_name(entry["ad"].split(",")[0])]
    c.location_name = entry["ad"]
    c.generic.update(c.location_tokens)
    c.sources["companyHqGeo"] = [Source("konumlar", key, c.pending.get("konum") or key, [entry["geo"]], learned)]
    tail = "LinkedIn önerisi; onaylarsan kaydedilir" if learned else "kayıtlı"
    c.described["konum"] = f"Konum filtresi: {entry['ad']} ({tail}; şirketin o konumda ofisi olması yeterli)"
    c.pending.pop("konum", None)


def location_fallback(c: Criteria, loc: str, why: str):
    """Q32: konum kimligi yok -> konum filtresiz ara, kart merkez satirini kodla suz. Yer adi kelime OLMAZ."""
    c.filters.pop("companyHqGeo", None)
    c.sources.pop("companyHqGeo", None)
    c.location_tokens = [norm_name(loc)]
    c.location_name = loc
    c.described["konum"] = f"Konum: {loc} (konum filtresi yok; kart merkezi kodla süzülür)"
    c.notes.append(f"{why}; konum filtresiz arandı, merkez satırında '{loc}' geçenler alındı.")
    c.pending.pop("konum", None)


def _sector_filters(c: Criteria):
    """Bulunan sektorlerin kimliklerini TEK filtrede birlestirir (LinkedIn ayni filtredeki kimlikleri 'ya da' sayar)."""
    found = [p for p in c.sectors if p.entry]
    param = "industryCompanyVertical"
    if found:
        c.filters[param] = list(dict.fromkeys(i for p in found for i in p.entry["kimlikler"]))
        c.sources[param] = [Source("sektorler", p.key, p.phrase, list(p.entry["kimlikler"]), p.learned) for p in found]
        names = list(dict.fromkeys(p.entry["ad"] for p in found))
        tail = " (LinkedIn önerisi; onaylarsan kaydedilir)" if any(p.learned for p in found) else ""
        c.described["sektor"] = f"Sektör filtresi: {' ya da '.join(names)}{tail}"
    else:
        for d in (c.filters, c.sources):
            d.pop(param, None)
        c.described.pop("sektor", None)
    waiting = [p.phrase for p in c.sectors if not p.entry and not p.why]
    c.pending.pop("sektor", None)
    if waiting:
        c.pending["sektor"] = waiting


def _sector_part(c: Criteria, phrase: str) -> SectorPart:
    part = next((p for p in c.sectors if p.phrase == phrase), None)
    if part is None:
        part = SectorPart(phrase)
        c.sectors.append(part)
    return part


def use_sector(c: Criteria, key: str, entry: dict, learned: bool, phrase: str):
    part = _sector_part(c, phrase)
    part.key, part.entry, part.learned, part.why = key, entry, learned, ""
    _sector_filters(c)


def sector_fallback(c: Criteria, phrase: str, why: str):
    """Bu ifadenin LinkedIn sektoru bulunamadi; ne yapilacagina hepsi cozulunce settle_sectors karar verir."""
    part = _sector_part(c, phrase)
    part.entry, part.why = None, why
    _sector_filters(c)


def drop_company_filters(c: Criteria):
    """Kisi aramasinda yalnizca konum kullanilir: sektor, buyukluk ve kelime olcutleri cikarilir."""
    c.sectors = []
    _sector_filters(c)
    c.filters.pop("companySize", None)
    for k in ("buyukluk", "kelime"):
        c.described.pop(k, None)
    c.words, c.keywords = [], ""


def settle_sectors(c: Criteria):
    """Butun sektorler cozuldukten sonra. Hicbirinin kimligi yoksa ifadeler arama kelimesi olur (Q32; birden coksa
    OR ile). En az biri bulunduysa digerleri kelime YAPILMAZ (filtreyle birlikte aramayi daraltirdi), not dusulur."""
    missing = [p for p in c.sectors if p.why]
    if not missing:
        return
    found, notes = [p for p in c.sectors if p.entry], []
    if found:
        notes = [f"{p.why}; '{p.phrase}' aramaya katılmadı, diğer sektörle arandı." for p in missing]
    else:
        names = [p.phrase for p in missing]
        word = names[0] if len(names) == 1 else " OR ".join(f'"{n}"' if " " in n else n for n in names)
        if word not in c.words:
            c.words.append(word)
        c.described["sektor"] = f"Sektör: {' ya da '.join(names)} (sektör filtresi yok; kelimeyle arandı)"
        notes = [f"{p.why}; '{p.phrase}' arama kelimesi olarak kullanıldı." for p in missing]
    c.notes += [n for n in notes if n not in c.notes]


def finalize_keywords(c: Criteria):
    """Arama kelimesi: model anahtar kelimesi + sektor yedegi. Konum kelimeleri cikarilir (Q32), tekrarlar atilir."""
    banned = set(c.location_tokens) | ({norm_name(c.location_name)} if c.location_name else set())
    unique, seen = [], set()
    for w in c.words:
        kept = " ".join(t for t in w.split() if norm_name(t) not in banned)   # "oyun Bursa" -> "oyun"
        n = norm_name(kept)
        if n and n not in seen and n not in banned:
            seen.add(n)
            unique.append(kept)
    c.keywords = " ".join(" ".join(unique).split())[:80]
    c.described.pop("kelime", None)
    if c.keywords:
        c.described["kelime"] = f"Arama kelimesi: {c.keywords}"


def build_criteria(hedef: Hedef, settings: dict) -> Criteria:
    """Modelin hedef tanimini ayar dosyasina gore filtrelere cevirir. Model kimlik uretemez: sadece ayar
    anahtari secer. Ayarda olmayan konum/sektor 'pending' olur: agent filtre kutusuyla kimligi ogrenir (Q31),
    ogrenemezse location_fallback / sector_fallback (Q32). Sonda finalize_keywords cagrilmalidir."""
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
    konumlar, sektorler = settings.get("konumlar", {}), settings.get("sektorler", {})
    loc = " ".join((hedef.konum or "").split())[:60]
    secs = split_sectors(hedef.sektor)
    if len(secs) > MAX_SECTOR_PHRASES:
        notes.append(f"Komut başına en fazla {MAX_SECTOR_PHRASES} sektör; aranmayanlar: {', '.join(secs[MAX_SECTOR_PHRASES:])}.")
        secs = secs[:MAX_SECTOR_PHRASES]
    # Model anahtari secmediyse bile ifade kayitli bir anahtara denk geliyorsa o kullanilir (onbellek, Q38)
    loc_key = hedef.konum_anahtari if hedef.konum_anahtari in konumlar else settings_key(loc) if loc else None
    if loc:
        c.pending["konum"] = loc
    if loc_key in konumlar:
        use_location(c, loc_key, konumlar[loc_key], learned=False)
    elif loc:
        c.location_tokens, c.location_name = [norm_name(loc)], loc
    # Modelin sectigi anahtar yalniz tek sektorde ve ifadeden dar degilse kullanilir; ifadenin kendi kaydi hep onceliklidir
    model_key = hedef.sektor_anahtari if hedef.sektor_anahtari in sektorler else None
    if not secs and model_key and not hedef.sektor:
        secs = [model_key]
    for sec in secs:
        key = settings_key(sec)
        if key not in sektorler and len(secs) == 1 and model_key and not narrower_key(sec, model_key):
            key = model_key
        c.generic.update(norm_name(w) for w in (sec, key))
        if key in sektorler:
            use_sector(c, key, sektorler[key], learned=False, phrase=sec)
        else:
            _sector_part(c, sec)
    _sector_filters(c)
    if hedef.buyuk:
        k = settings.get("buyukluk", {}).get("buyuk")
        if k:
            c.filters["companySize"] = list(k["kodlar"])
            c.described["buyukluk"] = f"Büyüklük filtresi: {k['ad']}"
    if hedef.anahtar_kelime and hedef.anahtar_kelime.strip():
        c.words.append(" ".join(hedef.anahtar_kelime.split()))
    # Q33: adi yalnizca arama kelimesi / yer / sektor ifadesi olan sayfalar ("Oyun", "Ankara", "Teknoloji")
    for w in [loc, hedef.anahtar_kelime or "", loc_key or ""]:
        if norm_name(w):
            c.generic.add(norm_name(w))
    finalize_keywords(c)
    return c


def location_match(card: CompanyCard, tokens: list[str]) -> bool:
    loc = norm_name(card.location)
    return bool(tokens) and any(t and t in loc for t in tokens)


@dataclass
class Selection:
    picked: list[CompanyCard]                 # takip edilecekler (sira = plan numarasi)
    skipped_following: list[CompanyCard]      # zaten takip edilenler (atlandi)
    excluded: list[tuple[CompanyCard, str]]   # kod ya da model eledi (neden)
    outside: list[CompanyCard]                # merkezi baska yerde ya da bilinmeyen secilenler (planda isaretlenir)
    filtered_out: list[CompanyCard]           # konum filtresi yokken merkez eslesmedigi icin atilanlar


# Yalnizca bu kelimelerden olusan ad bir is tanimidir, sirket adi degil ("Import & Export", "Dış Ticaret"); boyle
# sayfalara LinkedIn'de dunyanin her yerinden ilgisiz kisiler bagli gorunuyor.
TRADE_WORDS = set("import export importer exporter ithalat ihracat ithalatci ihracatci toptan toptanci perakende satis "
                  "ticaret trade trading wholesale retail sales business company companies sirket sirketi sirketler "
                  "sirketleri firma firmasi genel general dis ic international uluslararasi ve and the of".split())


def generic_name(name: str) -> bool:
    words = norm_name(name).split()
    return bool(words) and all(w in TRADE_WORDS for w in words)


def code_exclusions(cards: list[CompanyCard], criteria: Criteria) -> dict[int, str]:
    """Modele sormadan kodun eledikleri: baska sirketin alt sayfasi (Q36), adi yalnizca arama kelimesi olan
    sayfa (Q33), adi yalnizca genel is tanimi olan sayfa ("import export"). Bu kartlar modele gonderilmez."""
    out = {}
    for c in cards:
        if c.parent:
            out[c.no] = f"{c.parent} sayfasının alt sayfası"
        elif norm_name(c.name) in criteria.generic:
            out[c.no] = f"adı yalnızca arama ifadesi ('{c.name}'), şirket sayfası gibi görünmüyor"
        elif generic_name(c.name):
            out[c.no] = f"adı yalnızca genel bir iş tanımı ('{c.name}'), belirli bir şirket değil"
    return out


def select_companies(cards: list[CompanyCard], criteria: Criteria, eleme: Eleme | None, limit: int,
                     code_excluded: dict[int, str] | None = None, skip_following: bool = True,
                     count: int | None = None) -> Selection:
    """Q11/Q27 kurallari: kodun ve modelin elediklerini cikar; zaten takip edilenleri atla; merkezi konumla
    eslesenler once (takipciye gore), digerleri (merkezi baska yerde ya da bilinmeyen, Q37) sadece yetmezse.
    Konum filtresi yoksa (Q32) merkez eslesmeyenler atilir. "En buyuk N"de once calisan kademesi, sonra takipci.
    count: criteria.count yerine (kisi kesfi yedek sirketleri de ister)."""
    numbers = {c.no for c in cards}
    reasons = {e.no: e.neden.strip() for e in (eleme.elenenler if eleme else []) if e.no in numbers}
    reasons.update({n: why for n, why in (code_excluded or {}).items() if n in numbers})
    excluded = [(c, reasons[c.no]) for c in cards if c.no in reasons]
    rest = [c for c in cards if c.no not in reasons]
    skipped = [c for c in rest if skip_following and c.following == "takip ediliyor"]
    rest = [c for c in rest if c not in skipped]   # kisi kesfinde takip edilen sirket de aday (skip_following=False)
    by_followers = lambda c: (c.band, -(c.followers or 0))
    filtered_out = []
    if criteria.location_tokens:
        home = sorted([c for c in rest if location_match(c, criteria.location_tokens)], key=by_followers)
        away = sorted([c for c in rest if not location_match(c, criteria.location_tokens)], key=by_followers)
        if "companyHqGeo" not in criteria.filters:   # konum filtresiz arandi: merkez eslesmeyen kart konum disidir
            filtered_out, away = away, []
        ordered = home + away
    else:
        ordered = sorted(rest, key=by_followers)
    picked = ordered[:min(limit, count or criteria.count)]
    outside = [c for c in picked if criteria.location_tokens and not location_match(c, criteria.location_tokens)]
    return Selection(picked, skipped, excluded, outside, filtered_out)


def format_company_list(understood: str, search_lines: list[str], cards: list[CompanyCard], excluded: list,
                        filtered_out: list[CompanyCard], notes: list[str], outside: list[CompanyCard] = (),
                        location: str = "", search_line: str = "Arama    : tek şirket araması, yalnızca ilk sayfa") -> str:
    """Listeleme ciktisi: plan ve onay yok. Zaten takip edilen sirketler de listede, isaretli."""
    lines = ["", "=" * 60, "LİSTE (şirket)", "=" * 60, f"Anlaşılan: {understood.strip() or '-'}",
             search_line]
    lines += [f"  - {d}" for d in search_lines]
    lines.append(f"Şirketler: {len(cards) or 'bulunamadı'}")
    for i, c in enumerate(cards, 1):
        marks = ["takip ediyorsun"] if c.following == "takip ediliyor" else []
        if c in outside:
            marks.append(f"merkez {location} değil" if c.location else "merkez bilinmiyor")
        lines += [f"  {i}. {c.name} | {c.industry or '-'} | merkez: {c.location or '-'} | {c.followers_text or '-'}{_size(c)}"
                  + (f"  <- {', '.join(marks)}" if marks else ""), f"     {c.url}"]
    if excluded:
        lines.append("Elenenler:")
        lines += [f"  - {c.name}: {why}" for c, why in excluded]
    if filtered_out:
        lines.append(f"Merkezi {location} olmayanlar (atıldı): " + "; ".join(
            f"{c.name} ({c.location or '-'})" for c in filtered_out[:6]))
    if notes:
        lines.append("Notlar:")
        lines += [f"  - {x}" for x in notes]
    lines += ["Yalnızca listelendi; hiçbir işlem yapılmadı.", "=" * 60]
    return "\n".join(lines)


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
             criteria.search_line()]
    lines += [f"  - {d}" for d in criteria.lines()]
    lines.append(f"Bulunan  : {total} kart; istenen {criteria.count}, seçilen {len(sel.picked)}")
    if sel.picked:
        lines.append("Takip edilecek şirketler:")
        for i, c in enumerate(sel.picked, 1):
            flag = ("" if c not in sel.outside else "  <- merkez bilinmiyor" if not c.location
                    else f"  <- merkez {criteria.location_name} değil")
            lines += [f"  {i}. {c.name} | {c.industry or '-'} | merkez: {c.location or '-'} | {c.followers_text or '-'}{_size(c)}{flag}",
                      f"     {c.url}"]
    else:
        lines.append("Takip edilecek şirketler: yok")
    if sel.skipped_following:
        lines.append("Atlananlar (zaten takip ediliyor): " + "; ".join(c.name for c in sel.skipped_following))
    if sel.excluded:
        lines.append("Elenenler:")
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
