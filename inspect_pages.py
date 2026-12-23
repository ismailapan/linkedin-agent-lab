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
  python inspect_pages.py --baglanti https://www.linkedin.com/in/<1. derece bagantin>
      [--takip-edilen https://www.linkedin.com/in/<takip ettigin, bagli olmadigin biri>]
      [--begenilen-gonderi https://www.linkedin.com/feed/update/urn:li:activity:<...>]

Kesif modu icin (sirketler; profil/mesaj sayfalari ACILMAZ, hicbir seye tiklanmaz):
  python inspect_pages.py --sirket-arama "teknoloji"
      [--sirket https://www.linkedin.com/company/<takip ettigin bir sirket>/]
      [--sirket https://www.linkedin.com/company/<takip etmedigin bir sirket>/]
  ya da filtreli arama: tarayicida Konum/Sektor/Sirket buyuklugu secip adresi kopyala
  (keywords= kismini silebilirsin):
  python inspect_pages.py --sirket-arama-url "https://www.linkedin.com/search/results/companies/?companyHqGeo=..."
  -> inspect_output/sirket_yapisi.json. Sirket kartlarinin METIN satirlari da kaydedilir
     (sektor, konum, takipci/calisan sayisi gibi herkese acik sirket bilgileri).

Not: mesaj penceresini acmak, o kisiden gelen okunmamis mesajlari "okundu" yapabilir.
"""
import argparse
import asyncio
import json
import re
from pathlib import Path

from urllib.parse import parse_qs, quote, urlsplit

from playwright.async_api import Error as PlaywrightError

from browser_tools import _allowed_url, _goto, session

OUT_DIR = Path("inspect_output")
MAX_ITEMS = 600

# Sayfadaki (golge DOM ve pencereler dahil) gorunur etkilesimli ogeleri ve bolum
# kapsayicilarini toplar. Kapsayicilarin (gonderi, mesaj, liste ogesi) METNI alinmaz.
DUMP_JS = r"""
(maxItems) => {
  const INTERACTIVE = 'button,a[href],input,textarea,select,[contenteditable="true"],' +
    '[role=button],[role=link],[role=textbox],[role=menuitem],[role=checkbox],[role=switch],[role=tab]';
  const CONTAINER = 'dialog,article,[role=dialog],[role=alertdialog],[role=article],[role=menu],' +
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
    cards.push({ url, lines, buttons, card: card.tagName.toLowerCase() + (card.getAttribute('role') ? `[${card.getAttribute('role')}]` : '') });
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
                if n <= 3:
                    lines += [f"       buton: {b['text']!r} etiket: {b['label']!r}" for b in c["buttons"]]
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
    args = ap.parse_args()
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
