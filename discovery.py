"""Yapim sirasi 3. adim: kesif modu icin arama ve kart ayristirma (sadece OKUR, hicbir seye tiklamaz).

search_companies: LinkedIn sirket aramasinin ILK sayfasindaki kartlari okur ve ayristirir.
match_by_name   : komutta adi verilen sirketi kartlar arasinda kodla eslestirir (ad birebir ayniysa).
Birebir eslesme yoksa secimi model yapar (agent.py), kod da secilen adresin bu aramada
gercekten gorulup gorulmedigini denetler.
"""
import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

from actions import LinkedInUyari, _wait_for, company_root
from browser_tools import _auth_wall, _goto, _log, session
from planner import COMPANY_LABELS, Checked

MAX_CARDS = 10           # ilk sayfa
SEARCH_WAIT_MS = 8000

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


async def search_companies(page, keywords: str) -> list[CompanyCard]:
    """Sirket aramasi (ilk sayfa). Giris sayfasinda LinkedInUyari, diger sorunlarda RuntimeError."""
    session.page = page
    keywords = " ".join(keywords.split())[:80]
    if not keywords:
        raise ValueError("Arama kelimesi bos.")
    url = f"https://www.linkedin.com/search/results/companies/?keywords={quote(keywords)}"
    problem = await _goto(url, 1500)
    if _auth_wall(page.url):
        raise LinkedInUyari(f"LinkedIn giris/dogrulama sayfasi gosterdi ({page.url.split('?')[0]}). Elle kontrol et.")
    if problem:
        _log("search_companies", {"keywords": keywords}, problem)
        raise RuntimeError(problem)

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
    _log("search_companies", {"keywords": keywords}, f"{len(cards)} kart: " + ", ".join(c.name for c in cards))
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
    tur: Literal["adi_verilen_sirket", "diger"] = Field(description="Hedef turu; desteklenmeyen her sey 'diger'")
    sirket_adi: str | None = Field(default=None, description="Sadece adi_verilen_sirket icin: sirketin yalin adi")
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
