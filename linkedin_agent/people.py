"""Kesif modu: kisi bulma. Hicbir baglanti/takip/mesaj dugmesine TIKLAMAZ; sadece arar ve okur.

company_id     : sirket sayfasindaki "Daha fazla calisan ara" baglantisindan sirketin sayisal kimligi (Q56; onbellekli).
role_queries   : komuttaki rol ya da varsayilan rol gruplari -> OR'lu arama ifadeleri (Q43/Q44/Q53/Q54).
search_people  : kisi aramasinin ILK sayfasi (Q48); LinkedIn filtreleri dusururse FilterChanged.
parse_person   : kart satirlari -> PersonCard (satir sirasi 2026-12-24 denetiminde goruldu).
code_exclusions: baska sirkette calisan (Q42), rolu gecmiste kalan (Q45/Q55), konum disi kartlar.
cards_for_model: modele ADSIZ kart listesi (Q49).
name_match     : adi verilen kisi icin kart adi eslesmesi (2026-12-24 isim denetimi); eslesmeyi kod yapar.
"""
import json
import re
from dataclasses import dataclass, field
from itertools import zip_longest
from urllib.parse import parse_qs, quote, urlsplit

from pydantic import BaseModel, Field

from .actions import LinkedInUyari, _wait_for
from .browser_tools import LOG_FILE, _auth_wall, _goto, _log, session
from .discovery import FilterChanged, _fold, name_key, norm_name, save_settings
from .limits import MAX_PER_COMMAND

PEOPLE_SEARCH = "https://www.linkedin.com/search/results/people/"
PEOPLE_KEYS = ("keywords", "currentCompany", "geoUrn")
MAX_PEOPLE = MAX_PER_COMMAND            # komut basina en fazla kisi (config/limitler.json)
MAX_TERMS, MAX_QUERY = 6, 100   # Q54: bu sinirda calistigi goruldu; 13 terim / 218 karakter bos dondu
SEARCH_WAIT_MS = 8000
MAX_CARDS = 10

# Kisi kartlari: kartin ilk /in/ baglantisi, satirlari ve dugmeleri. Kartin tamami profil baglantisinin icinde
# olabildigi icin kart = en yakin liste ogesi. Ortak baglanti baglantilari ayri kart sayilmaz.
PEOPLE_CARDS_JS = r"""
(maxCards) => {
  const root = document.querySelector('main') || document.body;
  const short = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const seen = new Set(), cards = [];
  for (const a of root.querySelectorAll('a[href*="/in/"]')) {
    if (a.closest('aside')) continue;
    let card = a.closest('li,[role=listitem]');
    if (!card) { card = a; for (let i = 0; i < 8 && card.parentElement && card.innerText.length < 60; i++) card = card.parentElement; }
    if (seen.has(card)) continue;
    seen.add(card);
    const u = new URL(a.href, location.href);
    const buttons = [...card.querySelectorAll('button,[role=button]')].slice(0, 4)
      .map(b => ({ text: short(b.innerText, 40), label: short(b.getAttribute('aria-label'), 160) }));
    cards.push({ path: u.pathname.replace(/\/$/, ''), lines: card.innerText.split('\n').map(l => short(l, 200)).filter(Boolean).slice(0, 14), buttons });
    if (cards.length >= maxCards) break;
  }
  return cards;
}
"""

COMPANY_ID_JS = r"""
() => {
  const ids = [];
  for (const a of document.querySelectorAll('a[href*="/search/results/people"]')) {
    const raw = new URL(a.href, location.href).searchParams.get('currentCompany');
    if (raw) { try { ids.push(...JSON.parse(raw).map(String)); } catch (e) {} }
  }
  const urns = (document.documentElement.innerHTML.match(/urn:li:(?:fsd_company|organization|company):\d+/g) || [])
    .map(u => u.split(':').pop());
  return { ids, urns: [...new Set(urns)].slice(0, 5) };
}
"""

DEGREE_RX = re.compile(r"•\s*(1|2|3)\.?\+?")
BUTTON_RX = re.compile(r"^\s*(Bağlantı kur|Connect|Takip Et|Follow|Mesaj|Message|Beklemede|Pending)\s*$")
CURRENT_RX = re.compile(r"^\s*(?:Mevcut|Current)\s*:\s*(.+)$", re.I)
PAST_RX = re.compile(r"^\s*(?:Geçmiş|Past)\s*:\s*(.+)$", re.I)
AT_COMPANY_RX = re.compile(r"^(.+?) şirketinde\b|\bat (.+?)$", re.I)       # "Aselsan şirketinde CTO" / "CTO at Aselsan"
FOLLOWERS_RX = re.compile(r"^[\d.,]+\s*(B|K|Mn|M)?\s*(takipçi|followers?)$", re.I)
SOCIAL_RX = re.compile(r"ortak bağlantı|mutual connection|bağlantınız|takip ediyor|follows", re.I)
NAME_LABEL_RX = re.compile(r"^(.+?) adlı kullanıcı|^(?:Invite|Follow|Message) (.+?)(?: to connect)?$")


@dataclass
class PersonCard:
    no: int
    name: str
    url: str                       # https://www.linkedin.com/in/<ad>/
    degree: str | None = None      # "1" | "2" | "3"
    headline: str = ""
    location: str = ""
    button: str = ""               # karttaki ana dugme yazisi
    current: str = ""              # "Aselsan şirketinde CTO"
    past: str = ""                 # "Geçmiş:" satiri (varsa)

    @property
    def current_company(self) -> str:
        m = AT_COMPANY_RX.search(self.current)
        return (m.group(1) or m.group(2) or "").strip() if m else ""

    @property
    def pending(self) -> bool:
        return self.button in ("Beklemede", "Pending")


def profile_url(path: str) -> str:
    slug = path.split("/in/", 1)[-1].strip("/").split("/")[0]
    return f"https://www.linkedin.com/in/{slug}/" if slug else ""


def parse_person(no: int, raw: dict) -> PersonCard | None:
    """Satir sirasi: ad [• derece] / [• derece] / unvan (1-2 satir) / konum / dugme yazisi / [Mevcut: ...] /
    [Geçmiş: ...] / [N takipçi]. Ortak baglanti satirlari atilir."""
    url = profile_url(raw.get("path", ""))
    lines = [l for l in raw.get("lines", []) if l.strip() and not SOCIAL_RX.search(l)]
    if not url or not lines:
        return None
    name = re.sub(r"\s*[•·].*$", "", lines[0]).strip()
    for b in raw.get("buttons", []):          # ilk satir okunamazsa dugme etiketindeki ad
        m = NAME_LABEL_RX.match(b.get("label") or "")
        if not name and m:
            name = (m.group(1) or m.group(2)).strip()
    card = PersonCard(no=no, name=name or "?", url=url)
    m = DEGREE_RX.search(" ".join(lines[:2]))
    card.degree = m.group(1) if m else None
    rest = lines[1:]
    if rest and DEGREE_RX.fullmatch(rest[0].strip()):
        rest = rest[1:]
    btn = next((i for i, l in enumerate(rest) if BUTTON_RX.match(l)), None)
    meta = rest[:btn] if btn is not None else [l for l in rest if not (CURRENT_RX.match(l) or PAST_RX.match(l)
                                                                          or FOLLOWERS_RX.match(l))][:3]
    after = rest[btn + 1:] if btn is not None else rest
    if btn is not None:
        card.button = rest[btn].strip()
    if len(meta) >= 2:
        card.headline, card.location = " ".join(meta[:-1]), meta[-1]
    elif meta:
        card.headline = meta[0]
    for line in after:
        if CURRENT_RX.match(line):
            card.current = CURRENT_RX.match(line).group(1).strip()
        elif PAST_RX.match(line):
            card.past = PAST_RX.match(line).group(1).strip()
    if not card.button:
        for b in raw.get("buttons", []):
            if BUTTON_RX.match(b.get("text") or ""):
                card.button = b["text"].strip()
                break
    return card


# ---------------------------------------------------------------- sirket kimligi (Q56)

def company_slug(company_url: str) -> str:
    return urlsplit(company_url).path.strip("/").split("/")[1].lower()


async def company_id(page, company_url: str, settings: dict) -> tuple[str | None, bool]:
    """Doner: (kimlik, onbellekten mi). Onbellekte yoksa sirket sayfasi acilir, kimlik "Daha fazla calisan ara"
    baglantisindan (yoksa sayfa kaynagindaki urn'den) okunur ve HEMEN ayara yazilir (model secimi icermez)."""
    slug = company_slug(company_url)
    cached = settings.get("sirket_kimlikleri", {}).get(slug)
    if cached:
        return str(cached), True
    session.page = page
    problem = await _goto(company_url, 2500)
    if _auth_wall(page.url):
        raise LinkedInUyari(f"LinkedIn giris/dogrulama sayfasi gosterdi ({page.url.split('?')[0]}). Elle kontrol et.")
    if problem:
        _log("company_id", {"url": company_url}, problem)
        return None, False
    found = await page.evaluate(COMPANY_ID_JS)
    cid = (found["ids"] or found["urns"] or [None])[0]
    _log("company_id", {"url": company_url}, f"kimlik: {cid}")
    if cid:
        settings.setdefault("sirket_kimlikleri", {})[slug] = cid
        save_settings(settings)
    return cid, False


def forget_company_id(settings: dict, company_url: str):
    if settings.get("sirket_kimlikleri", {}).pop(company_slug(company_url), None) is not None:
        save_settings(settings)


# ---------------------------------------------------------------- rol ifadeleri (Q44/Q53/Q54)

@dataclass
class RoleQuery:
    name: str            # plan ekraninda: "Üst yönetim" ya da kullanicinin rolu
    terms: list[str]
    query: str
    note: str = ""       # kisaltma notu


def or_query(terms: list[str]) -> str:
    return " OR ".join(f'"{t}"' if (" " in t or "-" in t) else t for t in terms)


def capped(name: str, terms: list[str]) -> RoleQuery:
    """Q54: en fazla 6 terim ve 100 karakter; asan terimler SONDAN atilir (once modelin onerdikleri gelir sona)."""
    clean = []
    for t in terms:
        t = " ".join(str(t).replace('"', "").split())[:40]
        if t and _fold(t) not in map(_fold, clean):
            clean.append(t)
    kept = clean[:MAX_TERMS]
    while len(kept) > 1 and len(or_query(kept)) > MAX_QUERY:
        kept.pop()
    dropped = clean[len(kept):]
    note = f"arama ifadesi kısaltıldı, çıkarılan: {', '.join(dropped)}" if dropped else ""
    return RoleQuery(name, kept, or_query(kept), note)


ROLE_SPLIT_RX = re.compile(r"\s*[|/]\s*|\s+(?:ya\s+da|veya|yahut)\s+", re.I)


def split_roles(role: str | None) -> list[str]:
    """'CEO ya da Yönetici' / 'CEO | Yönetici' -> ayri unvanlar (tekrarsiz). "benzer unvan" gibi parcalar atilir."""
    parts = {}
    for p in ROLE_SPLIT_RX.split(" ".join((role or "").split())):
        p = p.strip(" ,;")[:40]
        if p and not re.match(r"(benzer|diger)\b", _fold(p)):
            parts.setdefault(_fold(p), p)
    return list(parts.values())


def role_queries(settings: dict, role: str | None, role_key: str | None, synonyms: list[str]) -> list[RoleQuery]:
    """Komutta rol varsa: TEK ifade (rol + ayardaki ya da modelin <=3 esanlamlisi). "Ya da" ile birden cok unvan varsa
    once unvanlarin kendisi, sonra karsiliklari sirayla birer birer eklenir (sinir asilinca sondakiler atilir).
    Rol yoksa varsayilan rol gruplari sirayla (Q53); agent sirket basina en fazla ilk ikisini arar."""
    groups = settings.get("roller", {})
    roles = split_roles(role)
    if roles:
        def group_of(r):
            return next((k for k, g in groups.items()
                         if _fold(r) in [_fold(k), _fold(g["ad"])] + [_fold(t) for t in g["terimler"]]), None)
        keys = [role_key] if len(roles) == 1 and role_key in groups else [group_of(r) for r in roles]
        lists = [groups[k]["terimler"] for k in dict.fromkeys(keys) if k]        # ayardaki liste (Q44)
        if None in keys:
            lists.append(list(synonyms or [])[:3])       # listede yok: modelin onerdigi <=3 esanlamli
        terms = roles + [t for row in zip_longest(*lists) for t in row if t]
        return [capped(" ya da ".join(roles), terms)]
    return [capped(groups[k]["ad"], groups[k]["terimler"]) for k in settings.get("varsayilan_roller", []) if k in groups]


# ---------------------------------------------------------------- arama

def people_url(keywords: str, company: str | None = None, geo: str | None = None) -> str:
    params = {"keywords": keywords}
    if company:
        params["currentCompany"] = json.dumps([company], separators=(",", ":"))
    if geo:
        params["geoUrn"] = json.dumps([geo], separators=(",", ":"))
    params["origin"] = "FACETED_SEARCH"
    return PEOPLE_SEARCH + "?" + "&".join(f"{k}={quote(v)}" for k, v in params.items())


def people_filters(url: str) -> dict:
    q = parse_qs(urlsplit(url).query)
    return {k: q[k][0] for k in PEOPLE_KEYS if k in q}


async def search_people(page, keywords: str, company: str | None = None, geo: str | None = None,
                        log_keywords: str | None = None) -> list[PersonCard]:
    """Kisi aramasinin ILK sayfasi. Hicbir seye tiklamaz. LinkedIn filtreleri degistirirse FilterChanged.
    log_keywords: loga anahtar kelime yerine yazilacak (isim aramasinda ad loga gitmez)."""
    session.page = page
    url = people_url(keywords, company, geo)
    log_args = {"keywords": log_keywords or keywords, "sirket": company, "geo": geo}
    problem = await _goto(url, 1500)
    if _auth_wall(page.url):
        raise LinkedInUyari(f"LinkedIn giris/dogrulama sayfasi gosterdi ({page.url.split('?')[0]}). Elle kontrol et.")
    if problem:
        _log("search_people", log_args, problem)
        raise RuntimeError(problem)
    want, got = people_filters(url), people_filters(page.url)
    if want != got:
        msg = f"LinkedIn kisi aramasi filtrelerini degistirdi (istenen {want}, acilan {got}); sonuclar kullanilmadi."
        _log("search_people", log_args, msg)
        raise FilterChanged(msg, want, got)

    async def has_cards():
        return await page.locator('main a[href*="/in/"]').count() > 0
    await _wait_for({"kart": has_cards}, timeout_ms=SEARCH_WAIT_MS)   # sonuc yoksa bos liste
    for _ in range(2):
        await page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
        await page.wait_for_timeout(800)
    raw = await page.evaluate(PEOPLE_CARDS_JS, MAX_CARDS)
    cards = [c for c in (parse_person(i, r) for i, r in enumerate(raw, 1)) if c]
    for i, c in enumerate(cards, 1):
        c.no = i
    _log("search_people", log_args, f"{len(cards)} kart")    # kisi adlari loga yazilmaz
    return cards


# ---------------------------------------------------------------- denetim ve model girdisi

# ---------------------------------------------------------------- adi verilen kisi

MAX_NAME_MATCHES = 5      # daha fazla birebir eslesmede liste gosterilmez, daha belirgin ipucu istenir
HIDDEN_NAMES = ("linkedin uyesi", "linkedin member")


def clean_person_name(name: str) -> str | None:
    """Aranacak ad: 2-5 kelime, en fazla 60 karakter, adres ya da rakam yok. Uymuyorsa None."""
    n = " ".join(str(name or "").replace('"', "").split())
    if not n or len(n) > 60 or not 2 <= len(n.split()) <= 5 or re.search(r"\d|/|linkedin\.com", n, re.I):
        return None
    return n


def name_tokens(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", _fold(text)).split()


def name_match(query: str, card_name: str) -> str | None:
    """Aranan adin HER kelimesi kart adinda TAM kelime olarak gecmeli (buyuk/kucuk harf, Turkce karakter, noktalama
    yok sayilir). Doner: 'birebir' | 'ek kelimeli' (ikinci ad, Dr. gibi) | None (kismi eslesme, "LinkedIn Üyesi")."""
    if _fold(card_name) in HIDDEN_NAMES:
        return None
    q, c = name_tokens(query), name_tokens(card_name)
    if not q or any(t not in c for t in q):
        return None
    return "birebir" if len(c) == len(q) else "ek kelimeli"


def in_location(card: "PersonCard", tokens: list[str]) -> bool:
    return any(t and t in norm_name(card.location) for t in tokens)


def term_in(text: str, terms: list[str]) -> bool:
    t = _fold(text)
    return any(re.search(r"(?<!\w)" + re.escape(_fold(x)) + r"(?!\w)", t) for x in terms)


def same_company(a: str, b: str) -> bool:
    """Q42 karsilastirmasi: kisa ad, uzun adin basindaki TAM kelimelere esitse ayni sirket; bosluk farki sayilmaz.
    "Netcad" = "Netcad Yazılım A.Ş.", "Türk Traktör" = "TürkTraktör"; ama "Aselsan" != "Aselsannet"."""
    short, long_ = sorted((a, b), key=lambda n: len(name_key(n)))
    key, words = name_key(short), norm_name(long_).split()
    if not key:
        return True          # okunamayan ad: eleme yok, LinkedIn sirket filtresine guvenilir
    return any("".join(words[:k]) == key for k in range(1, len(words) + 1))


def names_company(card: PersonCard, company: str) -> bool:
    """Kartin kendisi kisinin BUGUN bu sirkette oldugunu yaziyor mu: "Mevcut:" satiri ya da unvan satirinda sirket adinin
    ilk iki kelimesi (ad tek kelimeyse o) yan yana geciyor."""
    if card.current_company:
        return same_company(company, card.current_company)
    key, words = "".join(norm_name(company).split()[:2]), norm_name(card.headline).split()
    return bool(key) and any("".join(words[i:j]) == key for i in range(len(words)) for j in range(i + 1, min(i + 4, len(words)) + 1))


def code_exclusions(cards: list[PersonCard], company_name: str | None, terms: list[str],
                    location_tokens: list[str] | None = None, need_company: bool = False) -> dict[int, str]:
    """Modele gitmeden kodun eledikleri:
    - Q42: "Mevcut:" satiri BASKA bir sirketi gosteriyor (adlar sadelestirilerek karsilastirilir).
    - Q45/Q55: "Geçmiş:" satiri var ve unvan satirinda aranan rol YOK -> rol gecmiste.
    - Konum filtresi kurulamadiysa (Q32 yedegi): konum satirinda istenen yer gecmiyor.
    - need_company (sehir filtresi olmadan arandi): kartta o sirkette calistigi yazmiyor."""
    out = {}
    for c in cards:
        if company_name and c.current_company and not same_company(company_name, c.current_company):
            out[c.no] = f"başka şirkette çalışıyor ({c.current_company})"
        elif c.past and not term_in(c.headline, terms) and not (c.current and term_in(c.current, terms)):
            out[c.no] = "aranan rol geçmiş bir pozisyonda"
        elif location_tokens and not any(t and t in norm_name(c.location) for t in location_tokens):
            out[c.no] = f"konumu farklı ({c.location or 'yok'})"
        elif need_company and company_name and not names_company(c, company_name):
            out[c.no] = "şehir dışı aramada çıktı, kartında bu şirkette çalıştığı yazmıyor"
    return out


def cards_for_model(cards: list[PersonCard], terms: list[str]) -> str:
    """Q49: modele AD ve PROFIL ADRESI gitmez; numara, unvan, konum, derece, Mevcut satiri."""
    out = []
    for c in cards:
        parts = [f"{c.no}. unvan: {c.headline or '-'}", f"konum: {c.location or '-'}", f"derece: {c.degree or '?'}"]
        if c.current:
            parts.append(f"mevcut: {c.current}")
        if c.past:
            parts.append("not: eşleşme eski bir pozisyondan, unvan satırı güncel görünüyor" if term_in(c.headline, terms)
                         else "not: eşleşme eski bir pozisyondan")
        out.append(" | ".join(parts))
    return "\n".join(out)


class SecilenKisi(BaseModel):
    no: int = Field(description="Kart numarasi")
    gerekce: str = Field(description="Bu kisinin istenen rolu GERCEKTEN tasidigini gosteren kisa neden (Turkce)")


class KisiSecimi(BaseModel):
    secilenler: list[SecilenKisi] = Field(default_factory=list, description="Istenen rolu bugun tasiyan kisiler")


class MesajTaslagi(BaseModel):
    mesaj: str = Field(description="Turkce kisa mesaj taslagi; kisinin adi yerine {ad} yaz")


# ---------------------------------------------------------------- onceki islemler (loglardan)

def done_before(actions: tuple[str, ...] = ("send_connection",)) -> set[str]:
    """Loglarda daha once 'yapildi' / 'zaten_yapilmis' sonucu olan profil adresleri (sona / eklenmis, sorgusuz).
    Q50: ACoA kodlu adresle yapilan islemin gercek adresi 'kesif_adres' kaydiyla eslenir."""
    seen, alias = set(), {}
    if not LOG_FILE.exists():
        return seen
    for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        args = row.get("args") if isinstance(row.get("args"), dict) else {}
        if row.get("tool") == "kesif_adres":
            alias[norm_profile(args.get("kart", ""))] = norm_profile(args.get("profil", ""))
        elif row.get("tool") in actions and str(row.get("result", "")).startswith(("yapildi", "zaten_yapilmis")):
            if not args.get("dry_run"):
                seen.add(norm_profile(args.get("url", "")))
    for a, b in alias.items():
        if a in seen or b in seen:
            seen.update({a, b})
    seen.discard("")
    return seen


def norm_profile(url: str) -> str:
    path = urlsplit(url).path if url.startswith("http") else url
    slug = path.split("/in/", 1)[-1].strip("/").split("/")[0] if "/in/" in path else ""
    return f"https://www.linkedin.com/in/{slug.lower()}/" if slug else ""


def person_record(c: PersonCard) -> dict:
    """runs.jsonl icin: ad YOK; profil adresi (zaten logs/actions.jsonl'de var) ve unvan."""
    return {"url": c.url, "derece": c.degree, "unvan": c.headline[:80]}


@dataclass
class PickedPerson:
    card: PersonCard
    company: str                  # plan ekraninda
    reason: str
    steps: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
