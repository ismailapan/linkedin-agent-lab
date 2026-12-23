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
  Filtre kutusu (sirket aramasinda Konum/Sektor kutusuna yazar, LinkedIn onerisini secer, sonuclari gosterir;
  kisi ya da sirkete dokunmaz):
  python inspect_pages.py --filtre-kutusu "Ankara" [--filtre-turu konum|sektor] [--oneri-sayisi 1-3]
  -> inspect_output/filtre_kutusu_<tur>.json + filtre_<tur>_1..5.png ekran goruntuleri.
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
    ap.add_argument("--filtre-kutusu", help="sirket aramasinda filtre kutusuna yazilacak ifade, ornegin 'Ankara'")
    ap.add_argument("--filtre-turu", choices=("konum", "sektor"), default="konum", help="hangi filtre (varsayilan konum)")
    ap.add_argument("--oneri-sayisi", type=int, choices=(1, 2, 3), default=1,
                    help="filtre kutusunda kac oneri secilsin (coklu secim denemesi, varsayilan 1)")
    args = ap.parse_args()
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
