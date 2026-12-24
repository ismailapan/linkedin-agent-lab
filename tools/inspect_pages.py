"""Yapim sirasi 1. adim: LinkedIn sayfalarinin YAPISINI kaydeder, hicbir sey gondermez.

follow / like_post / send_message fonksiyonlarini yazmadan once, ilgili butonlarin ve
mesaj penceresinin sayfada nasil durdugunu gormemiz gerekiyor. Bu betik:
  - sadece sayfalari acar ve asagi kaydirir,
  - iki zararsiz tiklama yapar: profildeki "More" menusunu ve mesaj penceresini ACAR,
  - hicbir yere yazi yazmaz, hicbir seye "gonder/takip/begen" demez.

Kaydedilenler: buton/link/giris alanlarinin rolu, etiketi, kisa yazisi ve hangi bolumde
durdugu. Gonderi ve mesaj METINLERI kaydedilmez; incelenen kisilerin adlari {KISI} ile
maskelenir. Cikti inspect_output/ klasorune yazilir.

Kullanim:
  python tools/inspect_pages.py --baglanti https://www.linkedin.com/in/<1. derece bagantin>
      [--takip-edilen https://www.linkedin.com/in/<takip ettigin, bagli olmadigin biri>]
      [--begenilen-gonderi https://www.linkedin.com/feed/update/urn:li:activity:<...>]

Kesif modu icin (sirketler; profil/mesaj sayfalari ACILMAZ, hicbir seye tiklanmaz):
  python tools/inspect_pages.py --sirket-arama "teknoloji"
      [--sirket https://www.linkedin.com/company/<takip ettigin bir sirket>/]
      [--sirket https://www.linkedin.com/company/<takip etmedigin bir sirket>/]
  ya da filtreli arama: tarayicida Konum/Sektor/Sirket buyuklugu secip adresi kopyala
  (keywords= kismini silebilirsin):
  python tools/inspect_pages.py --sirket-arama-url "https://www.linkedin.com/search/results/companies/?companyHqGeo=..."
  Filtre kutusu (sirket aramasinda Konum/Sektor kutusuna yazar, LinkedIn onerisini secer, sonuclari gosterir;
  kisi ya da sirkete dokunmaz):
  python tools/inspect_pages.py --filtre-kutusu "Ankara" [--filtre-turu konum|sektor] [--oneri-sayisi 1-3]
  -> inspect_output/filtre_kutusu_<tur>.json + filtre_<tur>_1..5.png ekran goruntuleri.
  -> inspect_output/sirket_yapisi.json. Sirket kartlarinin METIN satirlari da kaydedilir
     (sektor, konum, takipci/calisan sayisi gibi herkese acik sirket bilgileri).

Kisi aramasi (hicbir seye tiklanmaz; sirket sayfasi + 2-3 kisi aramasi acilir):
  python tools/inspect_pages.py --kisi-sirket https://www.linkedin.com/company/<sirket>/ [--kisi-anahtar CEO]
      [--kisi-konum ankara]   (kesif_ayarlari.json'daki konum anahtari)
  Unvan denemesi (ayni sirkette anahtar kelime / unvan filtresi / OR'lu esanlamli arama karsilastirmasi):
  python tools/inspect_pages.py --kisi-sirket https://www.linkedin.com/company/<sirket>/ --kisi-unvan CEO
      [--kisi-esanlam "Genel Müdür"] [--kisi-esanlam "Chief Executive Officer"]
  Varsayilan roller denemesi (Q46: tum varsayilan roller + esanlamlilari TEK OR'lu aramada korunuyor mu?):
  python tools/inspect_pages.py --kisi-sirket https://www.linkedin.com/company/<sirket>/ --kisi-varsayilan-roller
  Isim aramasi denetimi (adi verilen kisi; hicbir seye tiklanmaz, profil acilmaz):
  python tools/inspect_pages.py --kisi-isim "Ad Soyad" [--kisi-sirket https://www.linkedin.com/company/<sirket>/]
      [--kisi-konum ankara]
  -> inspect_output/isim_arama_<tarih_saat>.json. Aranan ad ve kart adlari kaydedilmez; her kart icin sadece ad eslesme
     sinifi (tam / tam_ek_kelimeli / kismi / yok / gizli), ad satirindaki ekler ve okunan alanlar yazilir.
  -> inspect_output/kisi_arama.json. Kisi adlari {KISI}, profil adresleri /in/{PROFIL-n} olarak maskelenir,
     ortak baglanti satirlari atilir, ekran goruntusu alinmaz. Unvan/konum satirlari kalir.
  Her --kisi-sirket calismasinin sonunda (Q52): kartlarda "ACoA..." kodlu bir profil adresi varsa ILKI acilir
  (sadece goruntuleme, hicbir dugmeye dokunulmaz) ve hangi bicim adrese yonlendigi raporlanir (adres yazilmaz).

Sirket aramasi (--sirket-arama / --sirket-arama-url) kartlarinda sirketin sayisal kimligi aranir; kimligi olan
ILK kartin sirket sayfasi acilip "Daha fazla calisan ara" baglantisindaki kimlikle karsilastirilir (Q52).

Not: mesaj penceresini acmak, o kisiden gelen okunmamis mesajlari "okundu" yapabilir.
"""
import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

from urllib.parse import parse_qs, quote, urlsplit

from playwright.async_api import Error as PlaywrightError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # proje koku: linkedin_agent paketi

from linkedin_agent.browser_tools import _allowed_url, _goto, session
from linkedin_agent.discovery import SETTINGS_FILE, _fold as _fold_tr
from linkedin_agent.people import parse_person

OUT_DIR = Path("inspect_output")
MAX_ITEMS = 600

# Sayfadaki (golge DOM ve pencereler dahil) gorunur etkilesimli ogeleri ve bolum
# kapsayicilarini toplar. Kapsayicilarin (gonderi, mesaj, liste ogesi) METNI alinmaz.
DUMP_JS = r"""
(maxItems) => {
  const INTERACTIVE = 'button,a[href],input,textarea,select,label,[contenteditable="true"],' +
    '[role=button],[role=link],[role=textbox],[role=menuitem],[role=checkbox],[role=switch],[role=tab],' +
    '[role=option],[role=combobox],[role=radio]';
  const CONTAINER = 'dialog,article,fieldset,[role=dialog],[role=alertdialog],[role=article],[role=menu],[role=listbox],' +
    '[data-urn],[data-id],[data-view-name],[componentkey],h1,h2,h3';
  const short = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const parentOf = e => e.parentElement ||
    (e.getRootNode() instanceof ShadowRoot ? e.getRootNode().host : null);
  const describe = e => {
    const tag = e.tagName.toLowerCase(), role = e.getAttribute('role');
    const urn = e.getAttribute('data-urn') || '', view = e.getAttribute('data-view-name') || '';
    return tag + (role ? `[${role}]` : '') + (urn ? `{${urn.slice(0, 60)}}` : '') + (view ? `<${view}>` : '');
  };
  const isLandmark = e => ['main', 'aside', 'header', 'nav', 'footer', 'dialog', 'article', 'section', 'form'].includes(e.tagName.toLowerCase())
    || ['dialog', 'alertdialog', 'main', 'complementary', 'navigation', 'article', 'list', 'listitem', 'region', 'menu'].includes(e.getAttribute('role'))
    || e.hasAttribute('data-urn') || e.hasAttribute('data-view-name');
  const region = el => {
    const parts = [];
    for (let e = parentOf(el), d = 0; e && d < 60; e = parentOf(e), d++) if (isLandmark(e)) parts.push(describe(e));
    return parts.reverse().join(' > ');
  };
  const visible = e => {
    const r = e.getBoundingClientRect(), st = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none';
  };
  const out = [];
  const record = (el, kind, shadow) => {
    if (out.length >= maxItems || !visible(el)) return;
    const a = n => el.getAttribute(n);
    const href = el.tagName === 'A' ? (el.href || '').split(/[?#]/)[0].replace(/^https:\/\/www\.linkedin\.com/, '') : '';
    const keep = n => a(n) !== null ? a(n).slice(0, 80) : undefined;
    const item = {
      kind, tag: el.tagName.toLowerCase(), role: a('role') || undefined,
      text: kind === 'oge' || /^h[1-3]$/i.test(el.tagName) ? short(el.innerText, 80) || undefined : undefined,
      label: short(a('aria-label'), 140) || undefined, title: short(a('title'), 80) || undefined,
      placeholder: short(a('placeholder') || a('aria-placeholder') || a('data-placeholder'), 80) || undefined,
      pressed: keep('aria-pressed'), expanded: keep('aria-expanded'), checked: keep('aria-checked'),
      disabled: el.disabled || a('aria-disabled') === 'true' || undefined,
      type: keep('type'), editable: keep('contenteditable'), href: href.slice(0, 100) || undefined,
      urn: keep('data-urn'), dataId: keep('data-id'), view: keep('data-view-name'), componentkey: keep('componentkey'),
      id: a('id') ? a('id').slice(0, 50) : undefined,
      cls: (el.getAttribute('class') || '').split(/\s+/).filter(Boolean).slice(0, 4).join(' ') || undefined,
      shadow: shadow || undefined, region: region(el),
    };
    out.push(Object.fromEntries(Object.entries(item).filter(([, v]) => v !== undefined && v !== '')));
  };
  const visit = (root, shadow) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.matches(INTERACTIVE)) record(el, 'oge', shadow);
      else if (el.matches(CONTAINER)) record(el, 'bolum', shadow);
      if (el.shadowRoot) visit(el.shadowRoot, true);
    }
  };
  visit(document, false);
  return out;
}
"""


# Sirket arama sonuclarindaki kartlar: her sirket icin adres, kart satirlari ve karttaki butonlar.
# Sirket bilgisi herkese acik oldugu icin satir metinleri kaydedilir (kisi kartlari bu betikte okunmaz).
COMPANY_CARDS_JS = r"""
(maxCards) => {
  const root = document.querySelector('main') || document.body;
  const short = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const seen = new Set(), cards = [];
  for (const a of root.querySelectorAll('a[href*="/company/"]')) {
    const url = a.href.split(/[?#]/)[0].replace(/\/$/, '').replace(/^https:\/\/www\.linkedin\.com/, '');
    if (seen.has(url) || a.closest('aside')) continue;   // yan sutun (reklam/oneri) kartlari degil
    let card = a.closest('li,[role=listitem]');
    if (!card) { card = a; for (let i = 0; i < 8 && card.parentElement && card.innerText.length < 60; i++) card = card.parentElement; }
    seen.add(url);
    const lines = card.innerText.split('\n').map(l => short(l, 120)).filter(Boolean).slice(0, 12);
    const buttons = [...card.querySelectorAll('button,[role=button]')].slice(0, 4)
      .map(b => ({ text: short(b.innerText, 40), label: short(b.getAttribute('aria-label'), 140) }));
    // sayisal kimlik adaylari: kart HTML'indeki urn'ler, kimlik tasiyan baglantilar, sayisal sirket adresi
    const urns = [...new Set(card.outerHTML.match(/urn:li:(?:fsd_company|fs_normalized_company|fs_miniCompany|company|organization|fsd_organization):\d+/g) || [])].slice(0, 5);
    const idLinks = [...new Set([...card.querySelectorAll('a[href]')].map(x => x.href)
      .filter(h => /currentCompany|companyId|facetCurrentCompany|[?&]company=|\/company\/\d+/.test(h))
      .map(h => h.replace(/^https:\/\/www\.linkedin\.com/, '').slice(0, 200)))].slice(0, 3);
    cards.push({ url, lines, buttons, card: card.tagName.toLowerCase() + (card.getAttribute('role') ? `[${card.getAttribute('role')}]` : ''),
                 kimlik_adaylari: { urn: urns, baglantilar: idLinks } });
    if (cards.length >= maxCards) break;
  }
  return cards;
}
"""

# Sirket sayfasinin ust bolumu (ad, sektor, konum, takipci/calisan): ilk section'in satirlari
COMPANY_TOP_JS = r"""
() => {
  const sec = document.querySelector('main section') || document.querySelector('main');
  return sec ? sec.innerText.split('\n').map(l => l.replace(/\s+/g, ' ').trim().slice(0, 120)).filter(Boolean).slice(0, 15) : [];
}
"""


# Sirket sayfasindaki kisi aramasina giden baglantilar (adreste sadece sirket kimligi olur) ve sayfadaki
# sirket kimlikleri (urn:li:fsd_company:123). Kisisel bilgi tasiyan baglanti yazilari {SOSYAL} olur.
COMPANY_PEOPLE_LINKS_JS = r"""
() => {
  const short = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const social = /çalışıyor|work here|bağlantı|connection|takip ediyor|follows?/i;
  const out = [];
  for (const a of document.querySelectorAll('a[href*="/search/results/people"], a[href*="/people/"]')) {
    const r = a.getBoundingClientRect(), text = short(a.innerText, 100), label = short(a.getAttribute('aria-label'), 140);
    out.push({ href: a.href.replace(/^https:\/\/www\.linkedin\.com/, '').slice(0, 300), gorunur: r.width > 0 && r.height > 0,
               text: social.test(text) ? '{SOSYAL}' : text, label: social.test(label) ? '{SOSYAL}' : label,
               aside: !!a.closest('aside') });
    if (out.length >= 12) break;
  }
  const urns = [...new Set(document.documentElement.innerHTML.match(/urn:li:(?:fsd_company|organization|company):\d+/g) || [])];
  return { baglantilar: out, kimlikler: urns.slice(0, 8) };
}
"""

# Kisi arama kartlari: her kartin ilk /in/ baglantisi, satirlari, karttaki ad baglantilarinin yazilari (maskelemek
# icin) ve dugmeler. Ayni karttaki baska /in/ baglantilari (ortak baglantilar) ayri kart sayilmaz.
PEOPLE_CARDS_JS = r"""
(maxCards) => {
  const root = document.querySelector('main') || document.body;
  const short = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const seenCards = new Set(), cards = [];
  for (const a of root.querySelectorAll('a[href*="/in/"]')) {
    if (a.closest('aside')) continue;
    let card = a.closest('li,[role=listitem]');
    if (!card) { card = a; for (let i = 0; i < 8 && card.parentElement && card.innerText.length < 60; i++) card = card.parentElement; }
    if (seenCards.has(card)) continue;
    seenCards.add(card);
    const u = new URL(a.href, location.href);
    const names = [...card.querySelectorAll('a[href*="/in/"]')].flatMap(x => (x.innerText || '').split('\n'))
      .map(t => short(t, 80)).filter(Boolean);
    const buttons = [...card.querySelectorAll('button,[role=button],a[href*="/messaging/"],a[href*="/preload/"]')].slice(0, 6)
      .map(b => ({ tag: b.tagName.toLowerCase(), text: short(b.innerText, 40), label: short(b.getAttribute('aria-label'), 160),
                   href: b.tagName === 'A' ? new URL(b.href, location.href).pathname.slice(0, 40) : undefined }));
    cards.push({ path: u.pathname.replace(/\/$/, ''), params: [...u.searchParams.keys()], lines: card.innerText.split('\n').map(l => short(l, 160)).filter(Boolean).slice(0, 12),
                 names, buttons, card: card.tagName.toLowerCase() + (card.getAttribute('role') ? `[${card.getAttribute('role')}]` : '') });
    if (cards.length >= maxCards) break;
  }
  return cards;
}
"""

# Kisi aramasinin filtre cubugu ve sonuc sayisi: sonuc kartlarinin DISINDAKI gorunur dugmeler/girisler
SEARCH_BAR_JS = r"""
() => {
  const root = document.querySelector('main') || document.body;
  const short = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const items = [];
  for (const e of document.querySelectorAll('button,[role=button],input,a[href*="/search/results/"]')) {
    if (!vis(e) || e.closest('li,[role=listitem],aside,footer,header')) continue;
    items.push({ tag: e.tagName.toLowerCase(), text: short(e.innerText || e.value, 60), label: short(e.getAttribute('aria-label'), 120),
                 expanded: e.getAttribute('aria-expanded') || undefined, placeholder: e.getAttribute('placeholder') || undefined });
    if (items.length >= 30) break;
  }
  const count = (root.innerText.split('\n').map(l => short(l, 80)).find(l => /\d.*(sonuç|results?)/i.test(l)) || '');
  return { ogeler: items, sonuc_satiri: count };
}
"""

PEOPLE_SEARCH = "https://www.linkedin.com/search/results/people/"
PEOPLE_FILTERS = ("keywords", "currentCompany", "geoUrn", "network", "titleFreeText", "company", "origin")
MUTUAL_RX = re.compile(r"ortak bağlantı|ortak bağlantınız|mutual connection|bağlantınız|takip ediyor|follows", re.I)


def _people_filters(url: str) -> dict:
    query = parse_qs(urlsplit(url).query)
    return {k: query[k][0] for k in PEOPLE_FILTERS if k in query}


def _people_url(keywords: str, filters: dict, plain: dict | None = None) -> str:
    """filters: liste degerli parametreler (JSON), plain: duz metin parametreler (titleFreeText gibi)."""
    params = {"keywords": keywords} if keywords else {}
    params.update({k: v for k, v in (plain or {}).items() if v})
    params.update({k: json.dumps(v, separators=(",", ":")) for k, v in filters.items()})
    params["origin"] = "FACETED_SEARCH"
    return PEOPLE_SEARCH + "?" + "&".join(f"{k}={quote(v)}" for k, v in params.items())


LABEL_NAME_RX = re.compile(r"^(.+?) adlı kullanıcı|^(?:Invite|Follow|Message) (.+?)(?: to connect)?$")


def _mask_words(value, names: list[str]):
    """Adlari yalnizca TAM KELIME olarak {KISI} yapar ("kur" -> "kurmak" icinde degismez)."""
    names = sorted({n for n in names if n}, key=len, reverse=True)
    if not names:
        return value
    rx = re.compile(r"(?<!\w)(" + "|".join(re.escape(n) for n in names) + r")(?!\w)")
    def walk(v):
        if isinstance(v, str):
            return rx.sub("{KISI}", v)
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v
    return walk(value)


def _card_names(c: dict) -> set[str]:
    """Kartin sahibinin adi: kartin ILK satiri ("Ad Soyad • 2." -> "Ad Soyad") ve dugme etiketindeki
    "X adlı kullanıcıyı ..." kismi. Kart butunuyle profil baglantisinin icinde oldugu icin baglanti yazisi
    ad olarak KULLANILMAZ (unvan/konum satirlari da icinde)."""
    names = set()
    lines = c.get("lines", [])
    if lines:
        first = re.sub(r"\s*[•·].*$", "", lines[0]).strip()
        if first and len(first) <= 60:
            names.add(first)
    for b in c.get("buttons", []):
        m = LABEL_NAME_RX.match(b.get("label") or "")
        if m and (m.group(1) or m.group(2)):
            names.add((m.group(1) or m.group(2)).strip())
    for n in list(names):
        names.update(w for w in n.split() if len(w) >= 3)
    return names


def _mask_people_cards(cards: list[dict], start: int = 1) -> tuple[list[dict], list[str]]:
    """Kisi kartlarini maskeler: adlar {KISI} (tam kelime), profil adresi /in/{PROFIL-n}, ortak baglanti
    satirlari atilir. Doner: (maskeli kartlar, maskelenen adlar - ayni sayfanin diger kisimlari icin)."""
    out, all_names = [], []
    for n, c in enumerate(cards, start):
        names = sorted(_card_names(c), key=len, reverse=True)
        all_names += names
        slug = c["path"].split("/in/")[-1]
        lines = ["{ORTAK BAGLANTI / SOSYAL SATIR}" if MUTUAL_RX.search(l) else l for l in c.get("lines", [])]
        out.append({"no": n, "profil": f"/in/{{PROFIL-{n}}}", "profil_kimlik_turu": "ACoA kodu" if slug.startswith("ACoA") else "ozel ad",
                    "adres_parametreleri": c.get("params", []), "kart": c.get("card"),
                    "satirlar": _mask_words(lines, names), "dugmeler": _mask_words(c.get("buttons", []), names)})
    return out, all_names


def _or_query(terms: list[str]) -> str:
    """['CEO', 'Genel Müdür'] -> 'CEO OR "Genel Müdür"' (bosluklu ve tireli terimler tirnakli)."""
    return " OR ".join(f'"{t}"' if (" " in t or "-" in t) else t for t in terms)


# Q44 esanlamli listesi (kodlamada ayar dosyasina tasinacak). Anahtar: varsayilan rol grubu.
ROLE_SYNONYMS = {
    "Kurucu": ["Kurucu", "Founder", "Co-Founder", "Kurucu Ortak"],
    "CEO": ["CEO", "Genel Müdür", "Chief Executive Officer"],
    "CTO": ["CTO", "Chief Technology Officer", "Teknoloji Direktörü"],
    "İK": ["İnsan Kaynakları", "Talent Acquisition", "HR"],
}


def _fold(t: str) -> str:
    return " ".join(t.replace("İ", "i").replace("I", "i").lower().replace("ı", "i").split())


def _matched_terms(lines: list[str], terms: list[str]) -> list[str]:
    """Kart satirlarinda (tam kelime/ifade olarak) gecen arama terimleri."""
    text = _fold(" | ".join(lines))
    return [t for t in terms if re.search(r"(?<!\w)" + re.escape(_fold(t)) + r"(?!\w)", text)]


def _expand_roles(roles: list[str]) -> list[str]:
    """Ayardaki roller + Q44 esanlamlilari (rol hangi grubun listesindeyse o grubun tamami), tekrarsiz."""
    out = []
    for role in roles:
        group = next((syn for g, syn in ROLE_SYNONYMS.items() if _fold(role) in (_fold(g), *map(_fold, syn))), [role])
        out += [role, *group]
    return list(dict.fromkeys(out))


def _company_id_from_links(info: dict) -> tuple[str | None, list[str], str | None]:
    """COMPANY_PEOPLE_LINKS_JS ciktisindan sirket kimligi: (kimlik, baglantidaki kimlikler, kaynak)."""
    ids = []
    for link in info["baglantilar"]:
        raw = parse_qs(urlsplit(link["href"]).query).get("currentCompany", [""])[0]
        try:
            ids += [str(x) for x in json.loads(raw)] if raw else []
        except ValueError:
            pass
    urn_ids = [u.rsplit(":", 1)[1] for u in info["kimlikler"]]
    company_id = ids[0] if ids else (urn_ids[0] if urn_ids else None)
    source = "calisanlar baglantisi" if ids else "sayfa kaynagi (urn)" if urn_ids else None
    return company_id, ids, source


def _card_id_candidates(card: dict) -> list[str]:
    """Sirket kartindaki kimlik adaylarindan sayilar (sirayla, tekrarsiz)."""
    found = []
    cand = card.get("kimlik_adaylari") or {}
    for u in cand.get("urn", []):
        found.append(u.rsplit(":", 1)[1])
    for h in cand.get("baglantilar", []):
        q = parse_qs(urlsplit(h).query)
        for key in ("currentCompany", "companyId", "facetCurrentCompany", "company"):
            for raw in q.get(key, []):
                found += re.findall(r"\d{2,}", raw)
        m = re.search(r"/company/(\d+)", h)
        if m:
            found.append(m.group(1))
    return list(dict.fromkeys(found))


def _path_kind(path: str) -> str:
    if not path.startswith("/in/"):
        return "profil degil: " + (path.strip("/").split("/")[0] or "/")
    return "ACoA kodu" if path[4:].startswith("ACoA") else "ozel ad"


async def inspect_people(page, company_url: str, keyword: str, geo: dict | None,
                         titles: list[str] | None = None, default_roles: list[str] | None = None) -> dict:
    """Kisi aramasi denetimi (Q28 dahil). Sadece acar, kaydirir, okur; hicbir seye tiklamaz.
    1) sirket sayfasi: kisi aramasina giden baglantilar ve sirket kimligi
    default_roles varsa (Q46, hepsi + sirket): 2) varsayilan roller OR  3) roller + Q44 esanlamlilari OR
    titles varsa (Q40 unvan denemesi, hepsi + sirket): 2) keywords=unvan  3) titleFreeText=unvan
       4) keywords=unvan OR esanlamlar  5) titleFreeText=unvan OR esanlamlar
    hicbiri yoksa: 2) anahtar kelime + sirket  3) + konum  4) anahtar kelime + konum (sirketsiz)
    Son olarak (Q52) kartlardaki ilk "ACoA" kodlu profil acilir, yonlendigi adresin BICIMI kaydedilir."""
    session.page = page
    results, notes = {}, {}
    problem = await _goto(company_url, 3000)
    company_id = None
    if problem:
        notes["1_sirket_sayfasi"] = problem
    else:
        info = await page.evaluate(COMPANY_PEOPLE_LINKS_JS)
        company_id, ids, source = _company_id_from_links(info)
        results["1_sirket_sayfasi"] = {"url": page.url.split("?")[0], "title": await page.title(), **info,
                                       "baglantidaki_kimlikler": ids, "secilen_kimlik": company_id,
                                       "kimlik_kaynagi": source}
        if company_id is None:
            notes["1_sirket_sayfasi"] = "sirket kimligi bulunamadi (kisi aramasi baglantisi ve urn yok)"

    searches = []    # (ad, anahtar kelime, liste filtreleri, duz filtreler)
    terms = []       # kartlarda hangi terimin gectigini saymak icin
    if default_roles:
        expanded = _expand_roles(default_roles)
        terms = expanded
        if company_id:
            co = {"currentCompany": [company_id]}
            searches += [("2_varsayilan_roller", _or_query(default_roles), co, {}),
                         ("3_varsayilan_roller_esanlamli", _or_query(expanded), co, {})]
    elif titles:
        terms = titles
        if company_id:
            co = {"currentCompany": [company_id]}
            searches += [("2_anahtar_kelime", titles[0], co, {}), ("3_unvan_filtresi", "", co, {"titleFreeText": titles[0]})]
            if len(titles) > 1:
                orq = _or_query(titles)
                searches += [("4_anahtar_kelime_veya", orq, co, {}), ("5_unvan_filtresi_veya", "", co, {"titleFreeText": orq})]
    else:
        if company_id:
            searches.append(("2_kisi_sirket", keyword, {"currentCompany": [company_id]}, {}))
            if geo:
                searches.append(("3_kisi_sirket_konum", keyword, {"currentCompany": [company_id], "geoUrn": [geo["geo"]]}, {}))
        if geo:
            searches.append(("4_kisi_konum", keyword, {"geoUrn": [geo["geo"]]}, {}))
    next_no, acoa = 1, None
    for name, kw, filters, plain in searches:
        url = _people_url(kw, filters, plain)
        problem = await _goto(url, 3000)
        if problem:
            notes[name] = problem
            continue
        await _scroll(page, 2)
        raw_cards = await page.evaluate(PEOPLE_CARDS_JS, 10)
        cards, names = _mask_people_cards(raw_cards, next_no)
        for raw, card in zip(raw_cards, cards):
            if terms:
                card["eslesen_terimler"] = _matched_terms(card["satirlar"], terms)
            if acoa is None and raw["path"].startswith("/in/ACoA"):
                acoa = {"raw": raw, "no": card["no"], "arama": name}
        next_no += len(cards)
        bar = await page.evaluate(SEARCH_BAR_JS)
        got = _people_filters(page.url)
        results[name] = {"istenen_filtreler": _people_filters(url), "acilan_filtreler": got,
                         "anahtar_kelime_uzunlugu": len(kw), "anahtar_kelime_korundu": got.get("keywords", "") == kw,
                         "acilan_yol": urlsplit(page.url).path, "title": _mask_words(await page.title(), names),
                         "filtre_cubugu": _mask_words(bar, names), "kartlar": cards}
    results["9_acoa_profil"] = await _open_acoa(page, acoa)
    return {"notlar": notes, "sayfalar": results}


HIDDEN_NAMES = {"linkedin uyesi", "linkedin member"}
HIDDEN_WORDS = HIDDEN_NAMES | {"linkedin", "uyesi", "member"}
TR_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")


def _name_tokens(text: str) -> list[str]:
    """Ad karsilastirmasi: buyuk/kucuk harf, Turkce karakter ve noktalama yok sayilir."""
    return re.sub(r"[^\w\s]", " ", _fold_tr(text)).split()


def _name_class(query: str, card_name: str) -> str:
    """tam | tam_ek_kelimeli (ikinci ad, Dr., PhD gibi fazladan kelime) | kismi | yok | gizli ("LinkedIn Üyesi")."""
    if _fold_tr(card_name) in HIDDEN_NAMES:
        return "gizli"
    q, c = _name_tokens(query), _name_tokens(card_name)
    hits = sum(1 for t in q if t in c)
    if q and hits == len(q):
        return "tam" if len(c) == len(q) else "tam_ek_kelimeli"
    return "kismi" if hits else "yok"


def _name_line_extras(line: str) -> list[str]:
    """Ad satirindaki (derece oncesi) ekler; adin kendisi kaydedilmez."""
    first = re.sub(r"\s*[•·].*$", "", line).strip()
    out = []
    if "," in first:
        out.append("virgul")
    if re.search(r"[()\[\]]", first):
        out.append("parantez")
    if re.search(r"[^\w\s.,'’()\[\]-]", first):
        out.append("simge/emoji")
    return out


async def inspect_name(page, name: str, company_url: str | None, geo: dict | None) -> dict:
    """Isimle kisi aramasi denetimi. Sadece acar, kaydirir, okur; hicbir seye tiklamaz, profil acmaz.
    1) keywords=ad  2) keywords="ad" (tirnakli)  3) Turkce karaktersiz ad (farkliysa)
    4) ad + sirket (--kisi-sirket; kimlik sirket sayfasindan)  5) ad + konum (--kisi-konum)
    Kaydedilen: kartin ad eslesme sinifi (ad yok), parse_person ile okunan alanlar, ad satirindaki ekler.
    Ayni profil tum aramalarda ayni PROFIL-n numarasini alir (adres yok)."""
    session.page = page
    results, notes = {}, {}
    ascii_name = name.translate(TR_ASCII)
    searches = [("1_isim", name, {}), ("2_isim_tirnakli", f'"{name}"', {})]
    if ascii_name != name:
        searches.append(("3_isim_turkce_karaktersiz", ascii_name, {}))
    if company_url:
        problem = await _goto(company_url, 3000)
        if problem:
            notes["0_sirket_sayfasi"] = problem
        else:
            company_id, _, source = _company_id_from_links(await page.evaluate(COMPANY_PEOPLE_LINKS_JS))
            results["0_sirket_sayfasi"] = {"secilen_kimlik": company_id, "kimlik_kaynagi": source}
            if company_id:
                searches.append(("4_isim_sirket", name, {"currentCompany": [company_id]}))
            else:
                notes["0_sirket_sayfasi"] = "sirket kimligi bulunamadi; ad + sirket aramasi yapilmadi"
    if geo:
        searches.append(("5_isim_konum", name, {"geoUrn": [geo["geo"]]}))

    masks = {name: "{ARANAN AD}", f'"{name}"': "{ARANAN AD, tirnakli}", ascii_name: "{ARANAN AD, Turkce karaktersiz}"}
    words = {w for n in (name, ascii_name) for w in n.split()}
    query_words = sorted(words | {w.upper() for w in words} | {w.capitalize() for w in words}, key=len, reverse=True)

    def hide(filters: dict) -> dict:
        return {k: (masks.get(v, "{BASKA IFADE}") if k == "keywords" else v) for k, v in filters.items()}

    numbers = {}   # profil yolu -> n (aramalar arasinda ayni kisi ayni numara)
    for sname, kw, filters in searches:
        url = _people_url(kw, filters)
        problem = await _goto(url, 3000)
        if problem:
            notes[sname] = problem
            continue
        await _scroll(page, 2)
        raw_cards = await page.evaluate(PEOPLE_CARDS_JS, 10)
        got = _people_filters(page.url)
        cards, counts, exact_at, all_names = [], {}, [], list(query_words)
        for pos, raw in enumerate(raw_cards, 1):
            no = numbers.setdefault(raw["path"], len(numbers) + 1)
            masked, names = _mask_people_cards([raw], no)
            all_names += [n for n in names if _fold_tr(n) not in HIDDEN_WORDS]   # "LinkedIn Üyesi" ad degil
            parsed = parse_person(no, raw)
            pname = parsed.name if parsed else ""
            cls = _name_class(name, pname) if pname and pname != "?" else "ad_okunamadi"
            counts[cls] = counts.get(cls, 0) + 1
            if cls in ("tam", "tam_ek_kelimeli"):
                exact_at.append(pos)
            card = masked[0]
            card.update({"sira": pos, "ad_eslesmesi": cls, "ad_kelime_sayisi": len(_name_tokens(pname)),
                         "ad_satiri_ekleri": _name_line_extras(raw["lines"][0]) if raw.get("lines") else [],
                         "okunan": ({"derece": parsed.degree, "dugme": parsed.button, "unvan_var": bool(parsed.headline),
                                     "konum_var": bool(parsed.location), "mevcut_var": bool(parsed.current),
                                     "gecmis_var": bool(parsed.past)} if parsed else None),
                         "satirlar": _mask_words(card["satirlar"], query_words),
                         "dugmeler": _mask_words(card["dugmeler"], query_words)})
            cards.append(card)
        bar = await page.evaluate(SEARCH_BAR_JS)
        results[sname] = {"istenen_filtreler": hide(_people_filters(url)), "acilan_filtreler": hide(got),
                          "anahtar_kelime_korundu": got.get("keywords", "") == kw,
                          "acilan_yol": urlsplit(page.url).path,
                          "title": _mask_words(await page.title(), all_names),
                          "filtre_cubugu": _mask_words(bar, all_names),
                          "kart_sayisi": len(cards), "eslesme_sayilari": counts,
                          "tam_eslesen_siralar": exact_at, "kartlar": cards}

    first = results.get("1_isim", {}).get("kartlar", [])
    target = [c["no"] for c in first if c["ad_eslesmesi"] in ("tam", "tam_ek_kelimeli")]
    compare = {"1_isimde_tam_eslesen_profiller": [f"PROFIL-{n}" for n in target]}
    for sname, pg in results.items():
        if sname[0] in "2345" and "kartlar" in pg:
            seen = {c["no"] for c in pg["kartlar"]}
            compare[f"{sname}_icinde_bulunanlar"] = [f"PROFIL-{n}" for n in target if n in seen]
    results["9_karsilastirma"] = compare
    return {"notlar": notes, "sayfalar": results}


async def _open_acoa(page, acoa: dict | None) -> dict:
    """Q52: "ACoA" kodlu kart adresi acilinca nereye gidiyor? Sadece goruntuleme; hicbir dugmeye dokunulmaz.
    Kaydedilen: adres BICIMLERI (ACoA / ozel ad), ayni kisi mi (ad karsilastirmasi), canonical bicimi. Adres ve ad yok."""
    if acoa is None:
        return {"durum": "kartlarda ACoA kodlu profil adresi yoktu; profil acilmadi"}
    raw = acoa["raw"]
    problem = await _goto("https://www.linkedin.com" + raw["path"] + "/", 3000)
    out = {"kart_no": acoa["no"], "arama": acoa["arama"], "kart_adres_bicimi": _path_kind(raw["path"])}
    if problem:
        return {**out, "durum": problem}
    path = urlsplit(page.url).path.rstrip("/")
    canonical = await page.evaluate("() => (document.querySelector('link[rel=canonical]') || {}).href || ''")
    title_name = re.sub(r"^\(\d+\)\s*", "", await page.title()).split("|")[0].strip()
    names = _card_names(raw)
    return {**out, "durum": "acildi",
            "yonlenen_adres_bicimi": _path_kind(path),
            "adres_degisti": path != raw["path"].rstrip("/"),
            "canonical_bicimi": _path_kind(urlsplit(canonical).path.rstrip("/")) if canonical else "yok",
            "baslik_karttaki_adla_ayni": bool(title_name) and title_name in names,
            "adres_parametreleri": sorted(parse_qs(urlsplit(page.url).query))}


async def _verify_card_id(page, cards: list[dict]) -> dict:
    """Q52: karttaki kimlik, sirket sayfasindaki "Daha fazla calisan ara" kimligiyle ayni mi? Kimligi olan ILK kartin
    sayfasi acilir (sadece okunur). Kartlarin hicbirinde kimlik yoksa sayfa acilmaz."""
    with_id = [(n, c) for n, c in enumerate(cards, 1) if c["kimlikler"]]
    out = {"kimligi_olan_kart": len(with_id), "kart_sayisi": len(cards)}
    if not with_id:
        return {**out, "durum": "kartlarda sayisal kimlik yok; sirket sayfasi acilmadi"}
    n, card = with_id[0]
    problem = await _goto("https://www.linkedin.com" + card["url"] + "/", 3000)
    if problem:
        return {**out, "kart_no": n, "durum": problem}
    page_id, _, source = _company_id_from_links(await page.evaluate(COMPANY_PEOPLE_LINKS_JS))
    return {**out, "kart_no": n, "sirket": card["url"], "kart_kimlikleri": card["kimlikler"],
            "sayfa_kimligi": page_id, "sayfa_kimlik_kaynagi": source,
            "durum": "eslesti" if page_id and page_id == card["kimlikler"][0]
                     else "kartta var ama ilk aday degil" if page_id in card["kimlikler"] else "eslesmedi"}


async def inspect_companies(page, keywords: str | None, company_urls: list[str],
                            search_url: str | None = None) -> dict:
    """Sirket aramasi ve sirket sayfalari. Sadece acar, kaydirir ve okur; hicbir seye tiklamaz."""
    session.page = page
    results, notes = {}, {}
    if keywords and not search_url:
        search_url = f"https://www.linkedin.com/search/results/companies/?keywords={quote(keywords)}"
    if search_url:
        problem = await _goto(search_url, 3000)
        if problem:
            notes["7_sirket_arama"] = problem
        else:
            await _scroll(page, 2)
            dump = await _dump(page)
            dump["istenen_adres"] = search_url
            dump["acilan_adres"] = page.url  # arama adresinde kisisel bilgi yok, sadece filtreler
            dump["kartlar"] = await page.evaluate(COMPANY_CARDS_JS, 12)
            for c in dump["kartlar"]:
                c["kimlikler"] = _card_id_candidates(c)
            dump["kimlik_dogrulama"] = await _verify_card_id(page, dump["kartlar"])
            results["7_sirket_arama"] = dump
    for i, url in enumerate(company_urls, 1):
        name = f"8_sirket_sayfasi_{i}"
        problem = await _goto(url, 3000)
        if problem:
            notes[name] = problem
            continue
        dump = await _dump(page)
        dump["ust_bolum"] = await page.evaluate(COMPANY_TOP_JS)
        results[name] = dump
    return {"notlar": notes, "sayfalar": results}


FILTER_CHIP = {"konum": r"^\s*(Konum|Konumlar|Locations?)\s*$", "sektor": r"^\s*(Sektör|Sektörler|Industry|Industries)\s*$"}
FILTER_CHIP_LABEL = {"konum": r"(filtrele|Filter by).*(Konum|Location)", "sektor": r"(filtrele|Filter by).*(Sektör|Industr)"}
APPLY_RX = r"^\s*(Sonuçları göster|Show results|Uygula|Apply)\s*$"

# Acik filtre kutusundaki secenekler (oneri listesi, onay kutulari): metin + rol + isaretli mi
OPTIONS_JS = r"""
() => {
  const short = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 120);
  const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const out = [];
  for (const e of document.querySelectorAll('[role=option],[role=listbox] li,[role=checkbox],input[type=checkbox],fieldset label,[role=radio]')) {
    if (!vis(e) || e.closest('header')) continue;
    out.push({ tag: e.tagName.toLowerCase(), role: e.getAttribute('role') || undefined, text: short(e.innerText || e.value),
               label: short(e.getAttribute('aria-label')) || undefined, id: e.id || undefined,
               checked: e.checked ?? e.getAttribute('aria-checked') ?? undefined,
               forId: e.getAttribute('for') || undefined, selected: e.getAttribute('aria-selected') || undefined });
    if (out.length >= 40) break;
  }
  return out;
}
"""


async def inspect_filter_box(page, phrase: str, kind: str, picks: int = 1) -> dict:
    """Sirket aramasinda filtre kutusunu dener; picks > 1 ise ayni kutuda birden fazla oneri secmeyi dener. Sadece arama sayfasindaki filtre ogelerine dokunur; her adimda
    sayfa dokumu + ekran goruntusu alir. Bir adim olmazsa orada durur ve o ana kadar gorduklerini dondurur."""
    session.page = page
    OUT_DIR.mkdir(exist_ok=True)
    steps, notes = [], {}

    async def snap(name: str, extra: dict | None = None):
        shot = OUT_DIR / f"filtre_{kind}_{len(steps) + 1}.png"
        try:
            await page.screenshot(path=str(shot))
        except PlaywrightError:
            shot = None
        dump = await _dump(page)
        dump.update({"adim": name, "tam_adres": page.url, "ekran": str(shot) if shot else None,
                     "secenekler": await page.evaluate(OPTIONS_JS), **(extra or {})})
        steps.append(dump)

    async def first_visible(loc):
        for i in range(min(await loc.count(), 15)):
            el = loc.nth(i)
            if await el.is_visible() and not await el.evaluate("e => !!e.closest('header')"):
                return el
        return None

    problem = await _goto("https://www.linkedin.com/search/results/companies/?origin=FACETED_SEARCH", 3000)
    if problem:
        return {"notlar": {"acilis": problem}, "adimlar": steps}
    await snap("1_arama_sayfasi")

    chip_rx, label_rx = re.compile(FILTER_CHIP[kind]), re.compile(FILTER_CHIP_LABEL[kind], re.I)
    chip = await first_visible(page.locator("button, [role=button]").filter(has_text=chip_rx))
    if chip is None:
        chip = await first_visible(page.get_by_label(label_rx))
    if chip is None:
        notes["filtre_dugmesi"] = f"'{kind}' filtre dugmesi bulunamadi"
        return {"notlar": notes, "adimlar": steps}
    chip_text = " ".join((await chip.inner_text()).split()) or (await chip.get_attribute("aria-label") or "")
    await chip.click(timeout=5000)
    await page.wait_for_timeout(1500)
    await snap("2_filtre_acildi", {"tiklanan": chip_text})

    # Ust menudeki genel arama kutusuna ASLA yazilmaz (header haric tutulur)
    box = await first_visible(page.locator("input[type=text], input:not([type]), input[role=combobox], [role=combobox] input"))
    if box is None:
        notes["yazi_kutusu"] = "filtre icinde yazi kutusu bulunamadi"
        return {"notlar": notes, "adimlar": steps}
    box_info = {k: await box.get_attribute(k) for k in ("placeholder", "aria-label", "role", "id")}
    await box.click(timeout=5000)
    await box.press_sequentially(phrase, delay=120)   # oneri listesi tus olaylariyla tetikleniyor olabilir
    await page.wait_for_timeout(2500)
    await snap("3_yazildi", {"kutu": box_info})

    # Oneri sirasi: once ifadeyle baslayan, sonra bir kelimesi ifadeyle baslayan, sonra digerleri; esitlikte
    # LinkedIn'in kendi sirasi ("oyun" -> "Bilgisayar Oyunları", "Mobil Oyun Uygulamaları", ...)
    fold = lambda t: " ".join(t.replace("İ", "i").replace("I", "i").lower().replace("ı", "i").split())   # I/İ/ı farki yok
    want = fold(phrase)
    rules = (("ifadeyle_baslayan", lambda t: fold(t).startswith(want)),
             ("kelimesi_ifadeyle_baslayan", lambda t: any(w.startswith(want) for w in fold(t).split())),
             ("ilk_oneri", lambda t: True))
    rule_of = lambda t: next(i for i, (_, test) in enumerate(rules) if test(t))

    async def visible_options():
        options, out = page.locator("[role=option]"), []
        for i in range(min(await options.count(), 15)):
            o = options.nth(i)
            if await o.is_visible():
                out.append((o, " ".join((await o.inner_text()).split())))
        return out

    visible = await visible_options()
    if not visible:
        notes["oneri"] = "hic [role=option] onerisi gorulmedi (secenekler adim 3'te)"
        return {"notlar": notes, "adimlar": steps}
    order = sorted(range(len(visible)), key=lambda i: (rule_of(visible[i][1]), i))
    targets = [visible[i][1] for i in order[:picks]]
    picked = []
    for n, target in enumerate(targets, 1):
        current, found = (visible, "ilk_liste") if n == 1 else (await visible_options(), "liste_acik_kaldi")
        el = next((o for o, t in current if t == target), None)
        if el is None and n > 1:
            # Liste kapandi ya da yazi silindi: ayni kutuya ifadeyi yeniden yaz
            again = None
            if box_info.get("placeholder"):
                again = await first_visible(page.get_by_placeholder(box_info["placeholder"], exact=True))
            if again is None:
                notes[f"oneri_{n}"] = "ikinci secim icin yazi kutusu tekrar bulunamadi"
                break
            await again.click(timeout=5000)
            await again.fill("")
            await again.press_sequentially(phrase, delay=120)
            await page.wait_for_timeout(2500)
            current, found = await visible_options(), "yeniden_yazildi"
            el = next((o for o, t in current if t == target), None)
        if el is None:
            notes[f"oneri_{n}"] = f"'{target}' onerisi ikinci kez gorulmedi; gorulenler adimda"
            await snap(f"4_oneri_{n}_bulunamadi", {"aranan": target, "oneriler": [t for _, t in current]})
            break
        await el.click(timeout=5000)
        await page.wait_for_timeout(1500)
        picked.append(target)
        await snap("4_oneri_secildi" if picks == 1 else f"4_oneri_secildi_{n}",
                   {"secilen": target, "secim_kurali": rules[rule_of(target)][0], "bulunus": found,
                    "oneriler": [t for _, t in current]})
    if not picked:
        return {"notlar": notes, "adimlar": steps}
    if len(targets) < picks:
        notes["oneri_sayisi"] = f"{picks} oneri istendi, listede {len(targets)} vardi"

    # Uygula: LinkedIn'de "Sonuçları göster" bir BAGLANTI (<a href>), buton degil.
    # Ad metnin BASINDA olmali ("LinkedIn uygulamasını yükleyin" gibi alt bilgi baglantilari eslesmesin);
    # ust menu, alt bilgi ve yan sutun (aside) disarida.
    apply_rx = re.compile(r"^\s*(Sonuçları göster|Show results)", re.I)
    apply = None
    cands = page.locator("button, a, [role=button]").filter(has_text=apply_rx)
    for i in range(min(await cands.count(), 15)):
        el = cands.nth(i)
        if await el.is_visible() and not await el.evaluate("e => !!e.closest('header, footer, aside')"):
            apply = el
            break
    if apply is None:
        notes["uygula"] = "'Sonuçları göster' bulunamadi (secim kendiliginden uygulanmis olabilir; adim 4 adresine bak)"
        return {"notlar": notes, "adimlar": steps}
    apply_text = " ".join((await apply.inner_text()).split())
    # Baglantiysa tiklamadan once tam adresini kaydet: filtre kimligi zaten burada olabilir (arama adresi, kisisel bilgi yok)
    link = await apply.evaluate("e => e.tagName === 'A' ? e.href : null")
    link_info = {"uygula_ogesi": "baglanti" if link else "buton"}
    if link:
        link_info.update({"baglanti_adresi": link, "baglanti_filtreleri": _search_filters(link)})
        if not urlsplit(link).path.startswith("/search/results/"):
            notes["uygula"] = f"'{apply_text}' arama disi bir adrese gidiyor, tiklanmadi: {urlsplit(link).path}"
            steps[-1].update(link_info)
            return {"notlar": notes, "adimlar": steps}
    try:
        await apply.click(timeout=5000)
    except PlaywrightError as e:
        notes["uygula"] = f"'{apply_text}' tiklanamadi: {str(e).splitlines()[0]}"
        steps[-1].update(link_info)
        return {"notlar": notes, "adimlar": steps}
    await page.wait_for_timeout(3500)
    await snap("5_uygulandi", {"tiklanan": apply_text, **link_info, "secilenler": picked,
                               "filtreler": _search_filters(page.url)})
    return {"notlar": notes, "adimlar": steps}


def _names_from_title(title: str) -> list[str]:
    """'(1) Ad Soyad | LinkedIn' -> ['Ad Soyad', 'Ad', 'Soyad'] (maskelemek icin)."""
    full = re.sub(r"^\(\d+\)\s*", "", title).split("|")[0].strip()
    if not full or full.lower() == "linkedin":
        return []
    return [full] + [p for p in full.split() if len(p) >= 3]


def _mask(value, names: list[str]):
    if isinstance(value, str):
        for n in sorted(names, key=len, reverse=True):
            value = value.replace(n, "{KISI}")
        return value
    if isinstance(value, list):
        return [_mask(v, names) for v in value]
    if isinstance(value, dict):
        return {k: _mask(v, names) for k, v in value.items()}
    return value


async def _dump(page) -> dict:
    """Ana sayfayi ve (varsa) iframe'leri tarar."""
    frames = []
    for frame in page.frames:
        try:
            items = await frame.evaluate(DUMP_JS, MAX_ITEMS)
        except PlaywrightError as e:
            items = [{"kind": "hata", "text": e.message.splitlines()[0][:150]}]
        if items or frame == page.main_frame:
            frames.append({"frame": "ana" if frame == page.main_frame else frame.url.split("?")[0][:100],
                           "items": items})
    return {"url": page.url.split("?")[0], "title": await page.title(), "frames": frames}


async def _scroll(page, times: int = 4):
    for _ in range(times):
        await page.mouse.wheel(0, 1500)
        await page.wait_for_timeout(1200)
    await page.mouse.wheel(0, -20000)
    await page.wait_for_timeout(800)


async def _click_opener(page, pattern: str) -> str:
    """Ana bolumdeki ILK eslesen buton/linke tiklar. Sadece pencere/menu ACMAK icin kullanilir."""
    rx = re.compile(pattern, re.I)
    main = page.locator("main")
    target = main.get_by_role("button", name=rx).or_(main.get_by_role("link", name=rx)).first
    if not await target.count():
        return "bulunamadi"
    try:
        await target.click(timeout=5000)
    except PlaywrightError as e:
        return f"tiklanamadi: {e.message.splitlines()[0][:150]}"
    await page.wait_for_timeout(3500)
    return "acildi"


async def inspect(page, connected: str, followed: str | None, liked_post: str | None) -> dict:
    """Her adimin sonucunu (sayfa adi -> dokum) dondurur. Sayfa nesnesi disaridan verilir ki test edilebilsin."""
    session.page = page
    results, names, notes = {}, [], {}

    async def visit(name: str, url: str, scroll: bool = False):
        problem = await _goto(url, 3000)
        if problem:
            notes[name] = problem
            return False
        if scroll:
            await _scroll(page)
        results[name] = await _dump(page)
        return True

    # 1) Bagli oldugun kisinin profili: mesaj butonu, takip durumu, derece
    if await visit("1_baglanti_profil", connected):
        names += _names_from_title(results["1_baglanti_profil"]["title"])
        # 2) "More" menusu acik hali (takip/takipten cik gibi secenekler burada olabilir)
        state = await _click_opener(page, r"^(more|daha fazla i[sş]lem|diğer i[sş]lemler)")
        notes["2_more_menusu"] = state
        if state == "acildi":
            results["2_more_menusu"] = await _dump(page)
            await page.keyboard.press("Escape")
        # 3) Son etkinlikler: kisinin kendi gonderisi / yeniden paylasim ayrimi, begen butonu
        await visit("3_etkinlikler", connected.rstrip("/") + "/recent-activity/all/", scroll=True)

    # 4) Takip ettigin (bagli olmadigin) bir profil: "takip ediliyor" hali
    if followed and await visit("4_takip_edilen_profil", followed):
        names += _names_from_title(results["4_takip_edilen_profil"]["title"])

    # 5) Zaten begendigin bir gonderi: "begenildi" hali
    if liked_post:
        await visit("5_begenilen_gonderi", liked_post)

    # 6) En son: mesaj penceresini AC (yazi yazilmaz, gonderilmez)
    if await visit("6_mesaj_oncesi_profil", connected):
        state = await _click_opener(page, r"^(mesaj|message)")
        notes["6_mesaj_penceresi"] = state
        if state == "acildi":
            results["6_mesaj_penceresi"] = await _dump(page)

    return {"notlar": notes, "sayfalar": _mask(results, names), "maskelenen_ad_sayisi": len(names)}


SEARCH_FILTERS = ("keywords", "companyHqGeo", "companySize", "industryCompanyVertical")


def _search_filters(url: str) -> dict:
    """Arama adresindeki filtre parametreleri: {'companySize': '["G","H","I"]', ...}."""
    query = parse_qs(urlsplit(url).query)
    return {k: query[k][0] for k in SEARCH_FILTERS if k in query}


def _summary(report: dict) -> list[str]:
    """Konsola kisa ozet: sayfa basina oge sayisi ve aranan butonlarin bulunup bulunmadigi."""
    keys = {"takip": r"takip|follow", "begeni/tepki": r"tepki|beğen|react|like",
            "mesaj": r"mesaj|message", "yazi alani": r"^$", "gonder": r"gönder|send"}
    lines = []
    for name, dump in report["sayfalar"].items():
        if "kartlar" in dump:
            lines.append(f"{name}: {len(dump['kartlar'])} sirket karti")
            if dump.get("istenen_adres"):
                want, got = _search_filters(dump["istenen_adres"]), _search_filters(dump["acilan_adres"])
                lines.append(f"   filtreler: {got or 'yok'}")
                if want != got:
                    lines.append(f"   [!] LinkedIn filtreleri degistirdi; istenen: {want}")
            for n, c in enumerate(dump["kartlar"][:10], 1):
                lines.append(f"   {n:>2}. {c['url']} | " + " / ".join(c["lines"][:6]))
                lines.append(f"       kimlik adaylari: {c.get('kimlikler') or '-'} {c.get('kimlik_adaylari') or ''}")
                if n <= 3:
                    lines += [f"       buton: {b['text']!r} etiket: {b['label']!r}" for b in c["buttons"]]
        if "kimlik_dogrulama" in dump:
            lines.append(f"   KART KIMLIGI DOGRULAMA: {dump['kimlik_dogrulama']}")
        if "ust_bolum" in dump:
            lines.append(f"{name}: {dump['url']} | " + " / ".join(dump["ust_bolum"][:8]))
            follow = [i for f in dump["frames"] for i in f["items"] if i.get("kind") == "oge"
                      and re.search(r"takip|follow", f"{i.get('text', '')} {i.get('label', '')}", re.I)
                      and "aside" not in i.get("region", "")]
            lines += [f"   takip ogesi: {i.get('text')!r} etiket: {i.get('label')!r} bolge: {i.get('region', '')[:60]}" for i in follow[:4]]
        items = [i for f in dump["frames"] for i in f["items"]]
        found = []
        for key, rx in keys.items():
            if key == "yazi alani":
                hit = any(i.get("editable") == "true" or i.get("role") == "textbox" or i.get("tag") == "textarea" for i in items)
            else:
                hit = any(re.search(rx, f"{i.get('text', '')} {i.get('label', '')}", re.I) for i in items if i.get("kind") == "oge")
            found.append(f"{key}:{'var' if hit else '-'}")
        dialogs = sum(1 for i in items if "dialog" in f"{i.get('tag', '')}{i.get('role', '')}")
        lines.append(f"{name}: {len(items)} oge, {len(dump['frames'])} cerceve, {dialogs} pencere | " + " ".join(found))
    return lines


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--baglanti", help="1. derece baglantinin profil adresi")
    ap.add_argument("--takip-edilen", help="takip ettigin ama bagli olmadigin birinin profil adresi")
    ap.add_argument("--begenilen-gonderi", help="daha once begendigin bir gonderinin adresi")
    ap.add_argument("--sirket-arama", help="sirket aramasi icin kelime, ornegin 'teknoloji'")
    ap.add_argument("--sirket-arama-url", help="filtreli sirket aramasinin tam adresi (tarayicidan kopyala)")
    ap.add_argument("--sirket", action="append", default=[], help="sirket sayfasi adresi (en fazla 3 kez)")
    ap.add_argument("--filtre-kutusu", help="sirket aramasinda filtre kutusuna yazilacak ifade, ornegin 'Ankara'")
    ap.add_argument("--filtre-turu", choices=("konum", "sektor"), default="konum", help="hangi filtre (varsayilan konum)")
    ap.add_argument("--oneri-sayisi", type=int, choices=(1, 2, 3), default=1,
                    help="filtre kutusunda kac oneri secilsin (coklu secim denemesi, varsayilan 1)")
    ap.add_argument("--kisi-sirket", help="kisi aramasi denetimi: calisanlari aranacak sirketin sayfasi")
    ap.add_argument("--kisi-anahtar", default="CEO", help="kisi aramasindaki anahtar kelime (varsayilan CEO)")
    ap.add_argument("--kisi-konum", help="kesif_ayarlari.json'daki konum anahtari (ornegin ankara); Q28 denemesi")
    ap.add_argument("--kisi-unvan", help="unvan denemesi (Q40): anahtar kelime / unvan filtresi / OR'lu arama, ornegin CEO")
    ap.add_argument("--kisi-esanlam", action="append", default=[], help="unvanin esanlamlisi (en fazla 3), ornegin 'Genel Müdür'")
    ap.add_argument("--kisi-varsayilan-roller", action="store_true",
                    help="Q46 denemesi: kesif_ayarlari.json'daki varsayilan roller (ve Q44 esanlamlilari) tek OR'lu aramada")
    ap.add_argument("--kisi-isim", help="isimle kisi aramasi denetimi, ornegin 'Ad Soyad' "
                                        "(--kisi-sirket ve --kisi-konum ile daraltilabilir)")
    args = ap.parse_args()
    if args.kisi_isim is not None:
        name = " ".join(args.kisi_isim.replace('"', "").split())
        if not name or len(name) > 60 or len(name.split()) > 5:
            ap.error("--kisi-isim bos olamaz; en fazla 60 karakter ve 5 kelime")
        if (args.baglanti or args.sirket_arama or args.sirket_arama_url or args.sirket or args.filtre_kutusu
                or args.kisi_unvan or args.kisi_esanlam or args.kisi_varsayilan_roller):
            ap.error("--kisi-isim yalnizca --kisi-sirket ve --kisi-konum ile birlikte kullanilir")
        company_url = None
        if args.kisi_sirket:
            company_url = args.kisi_sirket.strip()
            if not (_allowed_url(company_url) and "/company/" in company_url):
                ap.error("--kisi-sirket https://www.linkedin.com/company/<ad>/ biciminde olmali")
        geo = None
        if args.kisi_konum:
            settings = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            konumlar = settings.get("konumlar", {})
            geo = konumlar.get(args.kisi_konum.strip().lower())
            if geo is None:
                ap.error(f"--kisi-konum ayarda yok; olanlar: {', '.join(konumlar)}")
        await session.start()
        try:
            report = await inspect_name(session.page, name, company_url, geo)
        finally:
            await session.stop()
        OUT_DIR.mkdir(exist_ok=True)
        out = OUT_DIR / f"isim_arama_{time.strftime('%Y%m%d_%H%M%S')}.json"   # calistirmalar birbirini silmesin
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        for sname, pg in report["sayfalar"].items():
            if sname.startswith("0_"):
                print(f"{sname}: kimlik={pg['secilen_kimlik']} ({pg['kimlik_kaynagi']})")
                continue
            if sname.startswith("9_"):
                print(f"{sname}:")
                for k, v in pg.items():
                    print(f"   {k}: {v}")
                continue
            print(f"{sname}: istenen {pg['istenen_filtreler']}")
            print(f"   acilan  {pg['acilan_filtreler']} yol={pg['acilan_yol']} "
                  f"anahtar_kelime_korundu={pg['anahtar_kelime_korundu']}")
            if pg["istenen_filtreler"] != pg["acilan_filtreler"]:
                print("   [!] LinkedIn filtreleri degistirdi")
            print(f"   sonuc satiri: {pg['filtre_cubugu']['sonuc_satiri']!r}")
            print(f"   {pg['kart_sayisi']} kart | eslesme: {pg['eslesme_sayilari']} | "
                  f"tam eslesen siralar: {pg['tam_eslesen_siralar']}")
            for c in pg["kartlar"]:
                ok = c["okunan"] or {}
                extras = ", " + "/".join(c["ad_satiri_ekleri"]) if c["ad_satiri_ekleri"] else ""
                print(f"     {c['sira']:>2}. {c['profil']} ({c['profil_kimlik_turu']}) [{c['ad_eslesmesi']}, "
                      f"{c['ad_kelime_sayisi']} kelime{extras}] derece={ok.get('derece')} dugme={ok.get('dugme')!r} "
                      f"mevcut={ok.get('mevcut_var')} | " + " / ".join(c["satirlar"][1:5]))
        for sname, note in report["notlar"].items():
            print(f"[NOT] {sname}: {note}")
        print(f"\nKaydedildi: {out}  (aranan ad ve kart adlari yok)")
        return
    if args.kisi_sirket is not None:
        if args.baglanti or args.sirket_arama or args.sirket_arama_url or args.sirket or args.filtre_kutusu:
            ap.error("--kisi-sirket diger seceneklerle birlikte kullanilmaz")
        url = args.kisi_sirket.strip()
        if not (_allowed_url(url) and "/company/" in url):
            ap.error("--kisi-sirket https://www.linkedin.com/company/<ad>/ biciminde olmali")
        keyword = " ".join(args.kisi_anahtar.split())[:60]
        titles = None
        if args.kisi_unvan is not None or args.kisi_esanlam:
            if args.kisi_unvan is None:
                ap.error("--kisi-esanlam sadece --kisi-unvan ile kullanilir")
            if args.kisi_konum:
                ap.error("--kisi-unvan denemesi --kisi-konum ile birlikte calistirilmaz")
            titles = [" ".join(t.replace('"', "").split())[:40] for t in [args.kisi_unvan, *args.kisi_esanlam]]
            if not all(titles) or len(titles) > 4:
                ap.error("--kisi-unvan bos olamaz; en fazla 3 --kisi-esanlam")
        settings = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        default_roles = None
        if args.kisi_varsayilan_roller:
            if titles or args.kisi_konum:
                ap.error("--kisi-varsayilan-roller, --kisi-unvan ve --kisi-konum ile birlikte calistirilmaz")
            groups = settings.get("roller", {})   # varsayilan_roller artik grup anahtari: her grubun ilk terimi
            raw = [groups[r]["terimler"][0] if r in groups else r for r in settings.get("varsayilan_roller", [])]
            default_roles = [" ".join(str(r).replace('"', "").split())[:40] for r in raw]
            default_roles = [r for r in default_roles if r] or [syn[0] for syn in ROLE_SYNONYMS.values()]
        geo = None
        if args.kisi_konum:
            konumlar = settings.get("konumlar", {})
            geo = konumlar.get(args.kisi_konum.strip().lower())
            if geo is None:
                ap.error(f"--kisi-konum ayarda yok; olanlar: {', '.join(konumlar)}")
        await session.start()
        try:
            report = await inspect_people(session.page, url, keyword, geo, titles, default_roles)
        finally:
            await session.stop()
        OUT_DIR.mkdir(exist_ok=True)
        out = OUT_DIR / "kisi_arama.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        for name, pg in report["sayfalar"].items():
            if name.startswith("9_"):
                print(f"{name}: {pg}")
                continue
            if name.startswith("1_"):
                print(f"{name}: kimlik={pg['secilen_kimlik']} ({pg['kimlik_kaynagi']}) urn={pg['kimlikler'][:3]}")
                for link in pg["baglantilar"][:6]:
                    print(f"   baglanti: {link['href'][:140]} | {link['text']!r} gorunur={link['gorunur']}")
                continue
            print(f"{name}: istenen {pg['istenen_filtreler']}")
            print(f"   acilan  {pg['acilan_filtreler']} yol={pg['acilan_yol']}")
            if pg["istenen_filtreler"] != pg["acilan_filtreler"]:
                print("   [!] LinkedIn filtreleri degistirdi")
            print(f"   anahtar kelime: {pg['anahtar_kelime_uzunlugu']} karakter, korundu={pg['anahtar_kelime_korundu']}")
            print(f"   sonuc satiri: {pg['filtre_cubugu']['sonuc_satiri']!r}")
            print("   filtre cubugu: " + " | ".join(i["text"] or i["label"] or "" for i in pg["filtre_cubugu"]["ogeler"][:14]))
            print(f"   {len(pg['kartlar'])} kart")
            if any("eslesen_terimler" in c for c in pg["kartlar"]):
                hits = sum(1 for c in pg["kartlar"] if c.get("eslesen_terimler"))
                print(f"   kart satirlarinda terim gecen: {hits}/{len(pg['kartlar'])}")
            for c in pg["kartlar"][:10 if "eslesen_terimler" in (pg["kartlar"] or [{}])[0] else 5]:
                terms = f" [terim: {', '.join(c['eslesen_terimler']) or '-'}]" if "eslesen_terimler" in c else ""
                print(f"     {c['no']:>2}. {c['profil']} ({c['profil_kimlik_turu']}){terms} | " + " / ".join(c["satirlar"][:6]))
                for b in c["dugmeler"][:3]:
                    print(f"         dugme: {b.get('text')!r} etiket: {b.get('label')!r}")
        for name, note in report["notlar"].items():
            print(f"[NOT] {name}: {note}")
        print(f"\nKaydedildi: {out}")
        return
    if args.filtre_kutusu is not None:
        phrase = " ".join(args.filtre_kutusu.split())
        if not phrase or len(phrase) > 60:
            ap.error("--filtre-kutusu bos olamaz ve 60 karakteri gecemez")
        if args.baglanti or args.sirket_arama or args.sirket_arama_url or args.sirket:
            ap.error("--filtre-kutusu diger seceneklerle birlikte kullanilmaz")
        await session.start()
        try:
            report = await inspect_filter_box(session.page, phrase, args.filtre_turu, args.oneri_sayisi)
        finally:
            await session.stop()
        OUT_DIR.mkdir(exist_ok=True)
        out = OUT_DIR / f"filtre_kutusu_{args.filtre_turu}.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        for st in report["adimlar"]:
            extra = {k: st[k] for k in ("tiklanan", "kutu", "secilen", "secim_kurali", "bulunus", "secilenler", "uygula_ogesi", "baglanti_adresi", "baglanti_filtreleri", "filtreler") if k in st}
            print(f"{st['adim']}: {len(st['secenekler'])} secenek {extra}")
            for o in st["secenekler"][:8]:
                print(f"     secenek: {o.get('role') or o.get('tag')} {o.get('text')!r}")
        if report["adimlar"]:
            print(f"son adres: {report['adimlar'][-1]['tam_adres']}")
        for name, note in report["notlar"].items():
            print(f"[NOT] {name}: {note}")
        print(f"\nKaydedildi: {out} (+ ekran goruntuleri filtre_{args.filtre_turu}_*.png)")
        return
    if not (args.baglanti or args.sirket_arama or args.sirket_arama_url or args.sirket):
        ap.error("--baglanti ya da --sirket-arama / --sirket-arama-url / --sirket verilmeli")
    if args.sirket_arama and args.sirket_arama_url:
        ap.error("--sirket-arama ile --sirket-arama-url birlikte verilemez")
    if args.baglanti and (args.sirket_arama or args.sirket_arama_url or args.sirket):
        ap.error("--baglanti ile sirket secenekleri ayri calistirilir")
    if args.sirket_arama_url and not args.sirket_arama_url.startswith(
            "https://www.linkedin.com/search/results/companies/"):
        ap.error("--sirket-arama-url https://www.linkedin.com/search/results/companies/ ile baslamali")
    if args.baglanti is None and (args.takip_edilen or args.begenilen_gonderi):
        ap.error("--takip-edilen ve --begenilen-gonderi sadece --baglanti ile kullanilir")
    if len(args.sirket) > 3:
        ap.error("en fazla 3 --sirket verilebilir")
    for url in filter(None, [args.baglanti, args.takip_edilen, args.begenilen_gonderi, *args.sirket]):
        if not _allowed_url(url):
            ap.error(f"izin verilmeyen adres: {url} (https://www.linkedin.com/... olmali)")
    for url in args.sirket:
        if "/company/" not in url:
            ap.error(f"sirket adresi degil: {url} (https://www.linkedin.com/company/... olmali)")

    await session.start()
    try:
        if args.baglanti:
            report = await inspect(session.page, args.baglanti, args.takip_edilen, args.begenilen_gonderi)
            out = OUT_DIR / "sayfa_yapisi.json"
        else:
            report = await inspect_companies(session.page, args.sirket_arama, args.sirket,
                                             args.sirket_arama_url)
            out = OUT_DIR / "sirket_yapisi.json"
    finally:
        await session.stop()

    OUT_DIR.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(_summary(report)))
    for name, note in report["notlar"].items():
        print(f"[NOT] {name}: {note}")
    print(f"\nKaydedildi: {out}  (gonderi ve mesaj metinleri yok, incelenen kisilerin adlari maskeli;"
          " sirket kartlarinin herkese acik satirlari var)")


if __name__ == "__main__":
    asyncio.run(main())
