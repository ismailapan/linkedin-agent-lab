"""Yapim sirasi 2. adim: LinkedIn islemleri, yapay zekasiz sabit fonksiyonlar.

Her fonksiyon tek bir islemi yapar, sonucunu DOGRULAR ve bir Result dondurur:
  yapildi | zaten_yapilmis | yapilamadi | prova | insan_gerekli (karar sende)
LinkedIn bir giris/dogrulama sayfasi ya da beklenmeyen bir pencere gosterirse, ya da yapilan tiklamanin
sonucu gorulmezse LinkedInUyari firlatilir: komutun kalani calismaz, uyari asilmaya calisilmaz.
Tiklamadan sonra cikan kisa bildirimler (toast) okunur ve kayda yazilir.

Kullanim (dogrudan komut, ek onay sorulmaz):
  python -m linkedin_agent.actions view    https://www.linkedin.com/in/<kisi>
  python -m linkedin_agent.actions connect https://www.linkedin.com/in/<kisi> [--dry-run]
  python -m linkedin_agent.actions follow  https://www.linkedin.com/in/<kisi> [--dry-run]
  python -m linkedin_agent.actions like    https://www.linkedin.com/in/<kisi> [--dry-run]       (en yeni kendi gonderisi)
  python -m linkedin_agent.actions like    https://www.linkedin.com/feed/update/<...> [--dry-run]  (belirli bir gonderi)
  python -m linkedin_agent.actions message https://www.linkedin.com/in/<kisi> --text "Merhaba ..." [--dry-run]
  python -m linkedin_agent.actions follow-company https://www.linkedin.com/company/<sirket>/ [--dry-run]

--dry-run: her seyi yapar, son tiklamadan once durur ("prova" doner).
"""
import argparse
import asyncio
import json
import re
import sys
import time
from dataclasses import dataclass, field
import random

from playwright.async_api import Error as PlaywrightError, Page, Locator

from .browser_tools import DIALOG_SELECTOR, LOG_FILE, _allowed_url, _auth_wall, _goto, _log, _open_dialogs, session
from .limits import DAILY_LIMITS

WAIT_MS = 10000                                            # bir sonucun gorunmesi icin en fazla bekleme
# Sayfanin altindaki kucuk "Mesajlasma" kutusu LinkedIn'in sayfa kodunun yuklendigini gosterir. Kod yuklenmeden
# yapilan tiklamalar bos gidebilir (More menusu acilmaz) ya da baska sayfaya gider (Message -> /messaging/compose/).
OVERLAY_READY = '#msg-overlay-list-bubble-header__button, .msg-overlay-list-bubble'
HYDRATE_MS = 6000
DIALOG_MS = 6000                                            # acilan pencerenin iceriginin gelmesi / kapanmasi icin


@dataclass
class Result:
    status: str                       # yapildi | zaten_yapilmis | yapilamadi | prova | insan_gerekli
    detail: str
    data: dict = field(default_factory=dict)


class LinkedInUyari(Exception):
    """LinkedIn giris, dogrulama ya da beklenmeyen bir uyari gosterdi, ya da tiklamanin sonucu gorulmedi; her sey durmali."""


# ---------------------------------------------------------------- ortak yardimcilar

async def _move_mouse_naturally(page: Page, target_x: float, target_y: float):
    """Fareyi hafif kavisli (Bézier) adımlarla hedefe taşır."""
    start_x = random.uniform(100, 500)
    start_y = random.uniform(100, 500)
    
    ctrl_x = (start_x + target_x) / 2 + random.uniform(-60, 60)
    ctrl_y = (start_y + target_y) / 2 + random.uniform(-60, 60)
    
    steps = random.randint(15, 25)
    for i in range(1, steps + 1):
        t = i / steps
        x = (1 - t)**2 * start_x + 2 * (1 - t) * t * ctrl_x + t**2 * target_x
        y = (1 - t)**2 * start_y + 2 * (1 - t) * t * ctrl_y + t**2 * target_y
        
        await page.mouse.move(x, y)
        await asyncio.sleep(random.uniform(0.005, 0.015))

async def human_click(page: Page, locator: Locator, timeout: int = 5000):
    """Verilen Playwright Locator nesnesine insansı hareketle tıklar."""
    await locator.wait_for(state="visible", timeout=timeout)
    
    # Element ekran dışındaysa önce doğal şekilde görüş alanına kaydır
    await locator.scroll_into_view_if_needed(timeout=timeout)
    
    box = await locator.bounding_box()
    if not box:
        # Çok nadir durumlarda koordinat alınamazsa standart tıklamaya düş
        await locator.click(timeout=timeout)
        return

    # Butonun tam ortası yerine %25 - %75 aralığında rastgele bir nokta seç
    target_x = box["x"] + box["width"] * random.uniform(0.25, 0.75)
    target_y = box["y"] + box["height"] * random.uniform(0.25, 0.75)

    await _move_mouse_naturally(page, target_x, target_y)
    
    # Tıklamadan önce kısa odaklanma süresi
    await asyncio.sleep(random.uniform(0.08, 0.20))
    
    await page.mouse.down()
    await asyncio.sleep(random.uniform(0.04, 0.11))
    await page.mouse.up()

def _name_from_title(title: str) -> str:
    """'(1) Ad Soyad | LinkedIn' -> 'Ad Soyad'"""
    return re.sub(r"^\(\d+\)\s*", "", title).split("|")[0].strip()


def _done_today(action: str) -> int:
    """Bugun bu islemden kac tane 'yapildi' kaydi var (veri saklamadan, loglardan sayar)."""
    if not LOG_FILE.exists():
        return 0
    today, count = time.strftime("%Y-%m-%d"), 0
    for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("d") == today and row.get("tool") == action and row.get("result", "").startswith("yapildi"):
            count += 1
    return count


def _finish(action: str, url: str, dry_run: bool, result: Result) -> Result:
    _log(action, {"url": url, "dry_run": dry_run}, f"{result.status}: {result.detail}")
    return result


async def _open_profile(page, url: str) -> str:
    """Profili acar; uyarida durur, hatada aciklama dondurur. Basarida kisinin adini dondurur."""
    if not _allowed_url(url) or "/in/" not in url:
        raise ValueError(f"Gecerli bir LinkedIn profil adresi degil: {url}")
    problem = await _goto(url, 2000)
    if _auth_wall(page.url):
        raise LinkedInUyari(f"LinkedIn giris/dogrulama sayfasi gosterdi ({page.url.split('?')[0]}). Elle kontrol et.")
    if problem:
        raise RuntimeError(problem)
    name = _name_from_title(await page.title())
    if not name or name.lower() == "linkedin":
        raise RuntimeError("Profil adi okunamadi; sayfa tam yuklenmemis olabilir.")
    await _wait_for({"hazir": lambda: page.locator(OVERLAY_READY).count()}, timeout_ms=HYDRATE_MS)   # gelmezse devam
    return name


async def _dialog_texts() -> list[str]:
    texts = []
    for d in await _open_dialogs():
        try:
            if (await d.get_attribute("data-view-name") or "").startswith("message-overlay"):
                continue   # acik sohbet pencereleri uyari degildir
            texts.append(" ".join((await d.inner_text()).split())[:300])
        except PlaywrightError:
            pass
    return texts


async def _stop_if_dialog():
    """Islemden once sayfada beklenmeyen bir pencere aciksa komutu durdurur (sohbet pencereleri sayilmaz)."""
    texts = await _dialog_texts()
    if texts:
        raise LinkedInUyari(f"Sayfada beklenmeyen bir pencere acik: {texts[0][:150]}. Islem yapilmadi.")


# Kisa sure gorunup kaybolan bildirimler (toast). LinkedIn'in bildirim alani (artdeco-toasts) ana sayfada degil,
# /preload/ cercevesinde olabiliyor (inspect_output'ta goruldu); bu yuzden tum LinkedIn cercevelerine bakilir.
NOTICE_SELECTOR = '.artdeco-toast-item:visible, [role="alert"]:visible, [role="status"]:visible'
FRAME_SELECTOR = NOTICE_SELECTOR + ', .artdeco-modal:visible'    # _dialog_texts yalniz ana sayfaya bakar
LIMIT_RX = re.compile(r"sınır|limit|kısıt|restrict|çok fazla|too many", re.I)


class _Notices:
    """Tiklamadan SONRA cikan bildirimleri toplar. poll, _wait_for'a kontrol olarak verilir: her turda okur,
    hep False doner (bildirim tek basina sonuc sayilmaz)."""

    def __init__(self, page):
        self.page, self.before, self.seen = page, set(), []

    async def _read(self) -> list[str]:
        out = []
        for frame in self.page.frames:
            is_main = frame == self.page.main_frame
            if not is_main and not _allowed_url(frame.url):
                continue
            loc = frame.locator(NOTICE_SELECTOR if is_main else FRAME_SELECTOR)
            try:
                texts = await asyncio.wait_for(loc.all_inner_texts(), timeout=1)
            except (PlaywrightError, asyncio.TimeoutError):
                continue
            out += [t for t in (" ".join(x.split())[:200] for x in texts) if t]
        return out

    async def start(self):
        self.before = set(await self._read())
        return self

    async def poll(self) -> bool:
        self.seen += [t for t in dict.fromkeys(await self._read()) if t not in self.before and t not in self.seen]
        return False

    async def limit_note(self) -> str:
        """Islem basarili olsa bile gosterilen sinir/kisitlama bildirimi (sonuc satirina eklenir)."""
        await self.poll()
        hits = [t for t in self.seen if LIMIT_RX.search(t)]
        return f" LinkedIn bildirimi: {' | '.join(hits)}" if hits else ""


async def _stop_unverified(page, what: str, notices: _Notices):
    """Tiklandi ama sonuc gorulmedi: gorunen her isareti (giris sayfasi, pencere, bildirim) yazip komutu durdurur."""
    await notices.poll()
    if _auth_wall(page.url):
        what += f" LinkedIn giris/dogrulama sayfasi acildi ({page.url.split('?')[0]})."
    texts = await _dialog_texts()
    if texts:
        what += f" Açık pencere: {texts[0]}"
    what += f" LinkedIn bildirimi: {' | '.join(notices.seen)}" if notices.seen else " Bildirim görülmedi."
    raise LinkedInUyari(what)


async def _in_top_card(locator):
    """Eslesen ilk gorunur ogeyi dondurur; 'tanıyor olabileceğin kişiler' gibi <aside> bolumleri haric."""
    for i in range(min(await locator.count(), 10)):
        el = locator.nth(i)
        if await el.is_visible() and not await el.evaluate("e => !!e.closest('aside')"):
            return el
    return None


async def _wait_for(checks: dict, timeout_ms: int = WAIT_MS) -> str | None:
    """checks: ad -> async fonksiyon. Ilk True donenin adini dondurur, sure dolarsa None."""
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        for name, check in checks.items():
            try:
                if await check():
                    return name
            except PlaywrightError:
                pass
        await asyncio.sleep(0.3)
    return None


# LinkedIn profilin UST KARTINDA dereceyi yazmaz. Sayfadaki "• 2." yazilari Etkinlik bolumundeki gonderilerin
# YAZARLARINA aittir (paylasilan gonderide baskasi olabilir). Kesin isaretler: karttaki "Bağlantı kur" / "Beklemede"
# ve "..." menusundeki "Bağlantıyı kaldır". Bu oge yalnizca ARANIR, asla tiklanmaz.
REMOVE_RX = re.compile(r"^\s*(Bağlantıyı kaldır|Remove connection|Remove your connection\b.*)\s*$")
NOT_FIRST = "2/3"     # bagli degil; 2. mi 3. mu profilden kesin okunamiyor


def _invite_rx(name: str):
    n = re.escape(name)
    return re.compile(rf"^({n} adlı kullanıcıyı bağlantı kurmak için davet et|Invite {n} to connect)$")


def _pending_rx(name: str):
    n = re.escape(name)
    return re.compile(rf"^(Beklemede, {n} adlı|Pending, .*{n})")


def _own_post_degree(text: str, name: str) -> str | None:
    """Kisinin KENDI adinin hemen yaninda yazan derece ("Ad Soyad • 1."); baskasinin derecesi sayilmaz."""
    m = re.search(rf"(?<!\w){re.escape(name)}\s*[•·]\s*([123])(?:\.|st|nd|rd)", text)
    return m.group(1) if m else None


async def _degree(page, name: str) -> tuple[str | None, str]:
    """Doner: (derece, nereden okundu). Derece: "1" | "2" | "3" | "2/3" (bagli degil) | None (okunamadi).
    Gerekirse profil kartindaki "..." menusunu acip kapatir; menudeki hicbir ogeye tiklamaz."""
    main = page.locator("main")
    not_connected = main.get_by_label(_invite_rx(name)).or_(main.get_by_label(_pending_rx(name)))

    async def card_says_no():
        return await _in_top_card(not_connected) is not None

    async def has_more():
        return await _more_button(page) is not None

    await _wait_for({"hazir": card_says_no, "menu": has_more})
    text = " ".join((await main.first.inner_text()).split()) if await main.count() else ""
    own = _own_post_degree(text, name)
    other = own if own in ("2", "3") else NOT_FIRST
    if await card_says_no():
        return other, "profil kartı"
    if await _open_more(page):
        connected = await _visible_in_menu(page, REMOVE_RX) is not None
        invitable = (await _visible_in_menu(page, _invite_rx(name)) or await _visible_in_menu(page, _pending_rx(name))) is not None
        await page.keyboard.press("Escape")

        async def closed():
            return not await _menu_visible(page)
        await _wait_for({"kapandi": closed}, timeout_ms=2000)
        if connected != invitable:
            return ("1" if connected else other), "profil menüsü"
    return own, "kendi gönderisi" if own else "okunamadı"


# ---------------------------------------------------------------- islemler

async def view_profile(page, url: str) -> Result:
    """Profili acar ve okur. Metin agent'a verilmek icin data['text'] icinde doner (loga yazilmaz).
    Dereceyi kesinlestirmek icin "..." menusunu acip kapatabilir; baska hicbir seye tiklamaz."""
    try:
        name = await _open_profile(page, url)
    except (RuntimeError, ValueError) as e:
        return _finish("view_profile", url, False, Result("yapilamadi", str(e)))
    main = page.locator("main").first
    text = " ".join((await main.inner_text()).split()) if await main.count() else ""
    degree, source = await _degree(page, name)
    data = {"name": name, "degree": degree, "text": text[:4000]}
    return _finish("view_profile", url, False, Result(
        "yapildi", f"{name} profili okundu (derece: {degree or 'okunamadı'}, kaynak: {source})", data))


async def send_connection(page, url: str, dry_run: bool = False) -> Result:
    """Notsuz baglanti istegi gonderir ve butonun 'Beklemede' oldugunu dogrular."""
    action = "send_connection"
    if not dry_run and _done_today(action) >= DAILY_LIMITS[action]:
        return _finish(action, url, dry_run, Result("yapilamadi", f"Gunluk sinir doldu ({DAILY_LIMITS[action]})."))
    try:
        name = await _open_profile(page, url)
    except (RuntimeError, ValueError) as e:
        return _finish(action, url, dry_run, Result("yapilamadi", str(e)))

    main = page.locator("main")
    invite_rx = _invite_rx(name)
    invite = main.get_by_label(invite_rx)
    pending = main.get_by_label(_pending_rx(name))
    message = main.get_by_role("link", name=re.compile(r"^(Message|Mesaj)")).or_(
        main.get_by_role("button", name=re.compile(r"^(Message|Mesaj)")))

    async def top(loc):
        return await _in_top_card(loc) is not None

    # Sayfa hazir olana kadar bekle: davet, beklemede ya da (bagliysa) mesaj butonu gorunmeli
    await _wait_for({"hazir": lambda: top(invite.or_(pending).or_(message))})
    await _stop_if_dialog()

    if await top(pending):
        return _finish(action, url, dry_run, Result("zaten_yapilmis", f"{name} için istek zaten beklemede."))

    await asyncio.sleep(random.uniform(1.2, 2.8))

    target, from_menu = await _in_top_card(invite), False
    if target is None:   # bazi profillerde "Bağlantı kur" More menusunun icinde
        if await _open_more(page):
            from_menu = True
            # Menude SADECE etiketi bu kisiye davet olan oge aranir; "Bağlantıyı kaldır" vb. asla secilmez
            target = await _visible_in_menu(page, invite_rx)
            if target is None and await _visible_in_menu(page, REMOVE_RX):
                await page.keyboard.press("Escape")
                return _finish(action, url, dry_run, Result("zaten_yapilmis", f"{name} zaten 1. derece bağlantın."))
            if target is None and await _visible_in_menu(page, _pending_rx(name)):
                await page.keyboard.press("Escape")
                return _finish(action, url, dry_run, Result("zaten_yapilmis", f"{name} için istek zaten beklemede."))
    if target is None:
        if from_menu:
            await page.keyboard.press("Escape")
        return _finish(action, url, dry_run, Result("yapilamadi", f"{name} için 'Bağlantı kur' bulunamadı."))

    if dry_run:
        if from_menu:
            await page.keyboard.press("Escape")
        return _finish(action, url, dry_run, Result("prova", f"{name} için 'Bağlantı kur' bulundu, tıklanmadı."))

    dialogs_before = len(await _dialog_texts())
    notices = await _Notices(page).start()
    await human_click(page, target, timeout=5000)
    #await target.click(timeout=5000)

    # Pencereyi bulan seciciyle ayni (dialog[open] dahil); ad aria-label'dan ya da yazidan gelebilir
    no_note_rx = re.compile(r"^\s*(Not olmadan gönder(in)?|Send without a note)\s*$")
    dialogs = page.locator(DIALOG_SELECTOR)
    no_note = dialogs.get_by_role("button", name=no_note_rx).or_(dialogs.locator("button").filter(has_text=no_note_rx))

    async def new_dialog():
        return len(await _dialog_texts()) > dialogs_before

    async def no_note_visible():
        return await no_note.first.is_visible()

    async def settle(checks: dict) -> str | None:
        """Sonucu bekler. Pencere once bos kabuk ("0 bildirim") olarak acilip icerigi sonradan gelebiliyor ya da
        gonderimden sonra gec kapanabiliyor; bu yuzden pencere gorulunce asil sonuc icin DIALOG_MS daha beklenir."""
        seen = await _wait_for({"bildirim": notices.poll, **checks, "pencere": new_dialog})
        if seen == "pencere":
            seen = (await _wait_for({"bildirim": notices.poll, **checks}, timeout_ms=DIALOG_MS)
                    or ("pencere" if await new_dialog() else None))
        return seen

    seen = await settle({"beklemede": lambda: top(pending), "notsuz": no_note_visible})
    if seen == "pencere":
        raise LinkedInUyari(f"Bağlantı kur sonrası beklenmeyen pencere: {(await _dialog_texts() or ['?'])[0]}")
    if seen == "notsuz":
        dialog_text = " ".join((await _dialog_texts())[0:1])
        if name.split()[0] not in dialog_text:
            raise LinkedInUyari(f"Açılan pencere {name} ile ilgili görünmüyor: {dialog_text[:200]}")

        await asyncio.sleep(random.uniform(0.6, 1.4))
        await human_click(page, no_note.first, timeout=5000)
        
        #await no_note.first.click(timeout=5000)
        seen = await settle({"beklemede": lambda: top(pending)})
        if seen == "pencere":
            raise LinkedInUyari(f"Gönderim sonrası beklenmeyen pencere: {(await _dialog_texts() or ['?'])[0]}")
    if seen == "beklemede":
        return _finish(action, url, dry_run, Result(
            "yapildi", f"{name} için bağlantı isteği gönderildi (Beklemede).{await notices.limit_note()}"))
    await _stop_unverified(page, f"{name}: tıklandı ama 'Beklemede' görülmedi. Tekrar deneme; profile elle bak.", notices)


# Profil kartindaki uc nokta (...) butonunun etiketi. LinkedIn arayuz dilini degistirebiliyor; bilinen karsiliklar:
MORE_RX = re.compile(r"^(More|More actions|Daha fazla|Daha fazla işlem|Daha fazla eylem|Daha fazla seçenek|"
                     r"Diğer|Diğer işlemler|Diğer eylemler|Diğer seçenekler)$", re.I)
# Etiket tanimazsa yedek: profil kartindaki ana islem butonunun (yazisina gore) hemen yanindaki acilir menu butonu
ACTION_TEXT_RX = re.compile(r"^\s*(Message|Mesaj|Mesaj gönder|Bağlantı kur|Connect|Takip Et|Follow|Beklemede|Pending)\s*$")


async def _more_button(page):
    """Profil kartindaki '...' butonu. Ust menudeki (header) 'More' asla secilmez: arama sadece main icinde."""
    main = page.locator("main")
    btn = await _in_top_card(main.get_by_role("button", name=MORE_RX))
    if btn is not None:
        return btn
    anchor = await _in_top_card(main.locator("button, a").filter(has_text=ACTION_TEXT_RX))
    if anchor is None:
        return None
    # Ana butona en yakin, icinde acilir buton olan kapsayici; oradaki YAZISIZ (ikonlu) acilir butonlar
    box = anchor.locator("xpath=ancestor::*[.//button[@aria-expanded]][1]")
    cands = box.locator("button[aria-expanded]")
    for i in range(min(await cands.count(), 5)):
        c = cands.nth(i)
        if (await c.is_visible() and not await c.evaluate("e => !!e.closest('aside')")
                and len((await c.inner_text()).strip()) <= 3):
            return c
    return None


async def _menu_visible(page) -> bool:
    """Acik bir menu var mi: icinde GORUNUR en az bir menu ogesi olan menu. Kapsayicinin kendi gorunurlugune
    bakilmaz; LinkedIn'de kapsayici sifir boyutlu olup ogeler disina tasarak cizilebiliyor."""
    return await page.get_by_role("menu").filter(has=page.locator('[role="menuitem"]:visible')).count() > 0


async def _more_info(page) -> str:
    """'More' menusu acilamadiginda tani bilgisi (sonraki denemede sorunu netlestirmek icin)."""
    more = await _more_button(page)
    expanded = await more.get_attribute("aria-expanded") if more else "-"
    menus = await page.get_by_role("menu").count()
    items = await page.locator('[role="menuitem"]:visible').count()
    labels = []   # profil kartindaki acilir butonlarin etiketleri: gercek etiketi ogrenmek icin
    exp = page.locator("main button[aria-expanded]:visible")
    for i in range(min(await exp.count(), 6)):
        b = exp.nth(i)
        labels.append((await b.get_attribute("aria-label") or (await b.inner_text()).strip() or "?")[:40])
    return (f"More butonu: {'var' if more else 'yok'}, aria-expanded={expanded}, menu={menus}, "
            f"görünür menü öğesi={items}, kart butonları={labels}")


async def _open_more(page) -> bool:
    """Profil kartindaki 'More' menusunu acar (aside'daki menulere dokunmaz) ve GERCEKTEN acildigini dogrular.
    Sayfa kodu yuklenmeden yapilan tiklama menuyu acmayabilir; menu acmak zararsiz oldugu icin bir kez daha denenir."""
    more = await _more_button(page)
    if more is None:
        return False
    for _ in range(2):
        if await _menu_visible(page):
            return True
        if await more.get_attribute("aria-expanded") == "true":   # isaret acik ama menu gorunmuyor: once kapat
            await human_click(page, more, timeout=5000)
            await asyncio.sleep(random.uniform(0.35, 0.70))
            #await more.click(timeout=5000)
            #await page.wait_for_timeout(300)

        await human_click(page, more, timeout=5000)
        #await more.click(timeout=5000)
        if await _wait_for({"menu": lambda: _menu_visible(page)}, timeout_ms=3000):
            return True
    return False


async def _visible_in_menu(page, rx) -> object | None:
    """Acik menude etiketi/adi rx ile BIREBIR eslesen ilk gorunur oge."""
    loc = page.get_by_role("menuitem", name=rx).or_(page.get_by_role("menu").get_by_label(rx))
    for i in range(min(await loc.count(), 5)):
        if await loc.nth(i).is_visible():
            return loc.nth(i)
    return None


async def follow(page, url: str, dry_run: bool = False) -> Result:
    """Kisiyi takip eder ve 'Takip ediliyor' durumunu dogrular. Takipten cikaran ogeye asla dokunmaz."""
    action = "follow"
    try:
        name = await _open_profile(page, url)
    except (RuntimeError, ValueError) as e:
        return _finish(action, url, dry_run, Result("yapilamadi", str(e)))

    n = re.escape(name)
    main = page.locator("main")
    # ^...$: "takip etmeyi bırakmak" / "Unfollow" gibi ters islemler eslesemez
    follow_rx = re.compile(rf"^({n} adlı kullanıcıyı takip et|Follow {n})$")
    following_rx = re.compile(rf"^(Takip ediliyor, {n} adlı|Following,? .*{n})")
    follow_btn, following = main.get_by_label(follow_rx), main.get_by_label(following_rx)
    ready = follow_btn.or_(following).or_(main.get_by_role("button", name=MORE_RX)).or_(
        main.locator("button, a").filter(has_text=ACTION_TEXT_RX))

    async def top(loc):
        return await _in_top_card(loc) is not None

    async def following_now() -> bool:
        """Takip durumu: once profil kartinda, yoksa More menusunde bakar (menuyu kapatir)."""
        if await top(following):
            return True
        if not await _open_more(page):
            return False
        found = await _visible_in_menu(page, following_rx) is not None
        await asyncio.sleep(random.uniform(0.4, 0.9))
        await page.keyboard.press("Escape")
        return found

    await _wait_for({"hazir": lambda: top(ready)})
    await _stop_if_dialog()

    await asyncio.sleep(random.uniform(1.2, 2.6))
    
    if await following_now():
        return _finish(action, url, dry_run, Result("zaten_yapilmis", f"{name} zaten takip ediliyor."))

    target, from_menu = await _in_top_card(follow_btn), False
    if target is None:
        if not await _open_more(page):
            return _finish(action, url, dry_run, Result(
                "yapilamadi", f"{name}: profil kartında 'Takip Et' yok ve 'More' menüsü açılamadı ({await _more_info(page)})."))
        from_menu = True
        await asyncio.sleep(random.uniform(0.5, 1.1))
        if await _visible_in_menu(page, following_rx):   # gec acilan menude durum gorunebilir
            await page.keyboard.press("Escape")
            return _finish(action, url, dry_run, Result("zaten_yapilmis", f"{name} zaten takip ediliyor."))
        target = await _visible_in_menu(page, follow_rx)
    if target is None:
        if from_menu:
            await page.keyboard.press("Escape")
        return _finish(action, url, dry_run, Result("yapilamadi", f"{name} için 'Takip Et' bulunamadı (More menüsü açıldı, öğe yok)."))

    if dry_run:
        if from_menu:
            await page.keyboard.press("Escape")
        return _finish(action, url, dry_run, Result("prova", f"{name} için 'Takip Et' bulundu, tıklanmadı."))

    dialogs_before = len(await _dialog_texts())
    notices = await _Notices(page).start()
    await human_click(page, target, timeout=5000)
    #await target.click(timeout=5000)

    async def new_dialog():
        return len(await _dialog_texts()) > dialogs_before

    seen = await _wait_for({"bildirim": notices.poll, "takip": lambda: top(following), "pencere": new_dialog}, timeout_ms=5000)
    if seen == "pencere":
        raise LinkedInUyari(f"Takip Et sonrası beklenmeyen pencere: {(await _dialog_texts())[0]}")
    if seen == "takip" or await following_now():   # menuden yapildiysa durum menude gorunur
        return _finish(action, url, dry_run, Result("yapildi", f"{name} takip edildi (Takip ediliyor).{await notices.limit_note()}"))
    await _stop_unverified(page, f"{name}: tıklandı ama 'Takip ediliyor' görülmedi. Tekrar deneme; profile elle bak.", notices)


# ---------------------------------------------------------------- sirket sayfasi

COMPANY_RX = re.compile(r"^https://www\.linkedin\.com/company/([^/?#]+)")
# Sirket sayfasinda takip durumu AYNI butondadir: "Takip ediliyor" butonuna tiklamak TAKIBI BIRAKIR.
# Bu yuzden tiklanacak buton yazisi/etiketi bastan sona sabitlenir; "Takip ediliyor" hicbir zaman tiklanmaz.
CO_FOLLOW_TEXT = re.compile(r"^\s*(Takip Et|Follow)\s*$")
CO_FOLLOWING_TEXT = re.compile(r"^\s*(Takip ediliyor|Following)\s*$")


def company_root(url: str) -> str:
    """https://www.linkedin.com/company/<ad>/posts/?x -> https://www.linkedin.com/company/<ad>/ (degilse ValueError)."""
    m = COMPANY_RX.match(url) if _allowed_url(url) else None
    if not m:
        raise ValueError(f"Gecerli bir LinkedIn sirket adresi degil: {url}")
    return f"https://www.linkedin.com/company/{m.group(1)}/"


async def _open_company(page, url: str) -> str:
    """Sirket sayfasini acar; uyarida durur, hatada aciklama dondurur. Basarida sirketin adini dondurur."""
    url = company_root(url)
    problem = await _goto(url, 2000)
    if _auth_wall(page.url):
        raise LinkedInUyari(f"LinkedIn giris/dogrulama sayfasi gosterdi ({page.url.split('?')[0]}). Elle kontrol et.")
    if problem:
        raise RuntimeError(problem)
    if "/company/" not in page.url:
        raise RuntimeError(f"Sirket sayfasi acilmadi (acilan: {page.url.split('?')[0]}).")
    h1 = await _in_top_card(page.locator("main h1"))
    name = " ".join((await h1.inner_text()).split()) if h1 is not None else ""
    if not name:   # yedek: "(2) Ravelos: Gönderiler | LinkedIn" -> "Ravelos"
        name = _name_from_title(await page.title()).split(":")[0].strip()
    if not name or name.lower() == "linkedin":
        raise RuntimeError("Sirket adi okunamadi; sayfa tam yuklenmemis olabilir.")
    await _wait_for({"hazir": lambda: page.locator(OVERLAY_READY).count()}, timeout_ms=HYDRATE_MS)   # gelmezse devam
    return name


def _company_buttons(page, name: str) -> tuple:
    """(takip et, takip ediliyor) konumlayicilari. Etiketle eslesme ad icerdigi icin tum main'de aranir;
    sadece yaziyla eslesme ise yalnizca ust bolumde (ilk section) aranir: gonderilerdeki ya da yan
    sutundaki baska sayfalarin butonlari karismasin."""
    n = re.escape(name)
    main, top = page.locator("main"), page.locator("main section").first
    follow_btn = main.get_by_role("button", name=re.compile(rf"^({n} adlı sayfayı takip edin|Follow {n})$")).or_(
        top.locator("button").filter(has_text=CO_FOLLOW_TEXT))
    following = main.get_by_role("button", name=re.compile(rf"^(Takip ediliyor\. {n} adlı|Following,? .*{n})")).or_(
        top.locator("button").filter(has_text=CO_FOLLOWING_TEXT))
    return follow_btn, following


async def _company_button_info(page) -> str:
    """Teshis icin: main'deki gorunur butonlarin yazilari (yan sutun haric)."""
    texts = []
    buttons = page.locator("main button:visible")
    for i in range(min(await buttons.count(), 15)):
        b = buttons.nth(i)
        if await b.evaluate("e => !!e.closest('aside')"):
            continue
        t = " ".join((await b.inner_text()).split()) or (await b.get_attribute("aria-label") or "")
        if t:
            texts.append(t[:40])
    return ", ".join(texts[:8]) or "buton yok"


async def view_company(page, url: str) -> Result:
    """Sirket sayfasini acar ve okur (plan icin). Hicbir seye tiklamaz."""
    try:
        name = await _open_company(page, url)
    except (RuntimeError, ValueError) as e:
        return _finish("view_company", url, False, Result("yapilamadi", str(e)))
    follow_btn, following = _company_buttons(page, name)
    state = await _wait_for({"takip ediliyor": lambda: _in_top_card(following),
                             "takip edilmiyor": lambda: _in_top_card(follow_btn)})
    top = page.locator("main section").first
    text = " ".join((await top.inner_text()).split())[:1500] if await top.count() else ""
    data = {"name": name, "following": state, "text": text}
    return _finish("view_company", url, False, Result("yapildi", f"{name} sayfası okundu (takip: {state or 'okunamadı'})", data))


async def follow_company(page, url: str, dry_run: bool = False) -> Result:
    """Sirket sayfasini takip eder ve 'Takip ediliyor' durumunu dogrular. 'Takip ediliyor' butonuna asla tiklamaz."""
    action = "follow_company"
    if not dry_run and _done_today(action) >= DAILY_LIMITS[action]:
        return _finish(action, url, dry_run, Result("yapilamadi", f"Gunluk sinir doldu ({DAILY_LIMITS[action]})."))
    try:
        name = await _open_company(page, url)
    except (RuntimeError, ValueError) as e:
        return _finish(action, url, dry_run, Result("yapilamadi", str(e)))

    follow_btn, following = _company_buttons(page, name)

    async def top(loc):
        return await _in_top_card(loc) is not None

    await _wait_for({"hazir": lambda: top(follow_btn.or_(following))})
    await _stop_if_dialog()

    await asyncio.sleep(random.uniform(1.2, 2.5))
    
    if await top(following):
        return _finish(action, url, dry_run, Result("zaten_yapilmis", f"{name} sayfası zaten takip ediliyor."))
    target = await _in_top_card(follow_btn)
    if target is None:
        return _finish(action, url, dry_run, Result(
            "yapilamadi", f"{name}: 'Takip Et' bulunamadı (sayfadaki butonlar: {await _company_button_info(page)})."))
    if dry_run:
        return _finish(action, url, dry_run, Result("prova", f"{name} için 'Takip Et' bulundu, tıklanmadı."))

    dialogs_before = len(await _dialog_texts())
    notices = await _Notices(page).start()
    await human_click(page, target, timeout=5000)
    #await target.click(timeout=5000)

    async def new_dialog():
        return len(await _dialog_texts()) > dialogs_before

    seen = await _wait_for({"bildirim": notices.poll, "takip": lambda: top(following), "pencere": new_dialog}, timeout_ms=5000)
    if seen == "pencere":
        raise LinkedInUyari(f"Sirket takibi sonrası beklenmeyen pencere: {(await _dialog_texts())[0]}")
    if seen == "takip":
        return _finish(action, url, dry_run, Result(
            "yapildi", f"{name} sayfası takip edildi (Takip ediliyor).{await notices.limit_note()}"))
    await _stop_unverified(page, f"{name}: tıklandı ama 'Takip ediliyor' görülmedi. Tekrar deneme; sayfaya elle bak.", notices)


REACTION_RX = re.compile(r"^(Tepki düğmesi durumu:|Reaction button state:)")
NO_REACTION_RX = re.compile(r"^(Tepki düğmesi durumu: tepki yok|Reaction button state: no reaction)$", re.I)
REPOST_RX = re.compile(r"yeniden paylaştı|reposted", re.I)
POST_PATHS = ("/feed/update/", "/posts/")
MAX_POSTS = 10                                  # en yeni kac gonderiye bakilacak


async def _reaction_state(btn) -> str:
    """'yok' | 'var' (herhangi bir tepki verilmis)"""
    if await btn.get_attribute("aria-pressed") == "true":
        return "var"
    return "yok" if NO_REACTION_RX.match(await btn.get_attribute("aria-label") or "") else "var"


async def _find_own_post(page, name: str):
    """Etkinlik sayfasinda kisinin KENDI yazdigi en yeni gonderinin beğen butonu.
    Menu etiketi baskasini gosteren (yeniden paylasim) ya da 'yeniden paylaştı' basligi olan gonderiler atlanir."""
    n = re.escape(name)
    own_rx = re.compile(rf"^({n} adlı kullanıcının gönderisi için kontrol menüsünü açın|Open control menu for post by {n})$")
    items = page.locator("main [role=listitem]").filter(has=page.get_by_label(REACTION_RX))
    skipped = 0
    for _ in range(3):                          # gonderiler kaydirdikca yuklenir
        for i in range(min(await items.count(), MAX_POSTS)):
            item = items.nth(i)
            if await item.evaluate("e => !!e.closest('aside')"):
                continue
            if not await item.get_by_label(own_rx).count() or REPOST_RX.search((await item.inner_text())[:250]):
                skipped += 1
                continue
            return item.get_by_label(REACTION_RX).first, i + 1, skipped
        if await items.count() >= MAX_POSTS:
            break
        skipped = 0
        await page.mouse.wheel(0, 2500)
        await page.wait_for_timeout(1500)
    return None, 0, skipped


def _same_person(a: str, b: str) -> bool:
    """Iki yazilis ayni kisi mi: kelimeler ayni, ya da kisa ad (en az 2 kelime) uzun adin basi ("Ad Soyad" / "Ad Soyad, PhD")."""
    short, long_ = sorted((re.findall(r"\w+", x.casefold()) for x in (a, b)), key=len)
    return short == long_ or (len(short) >= 2 and long_[:len(short)] == short)


async def like_post(page, url: str, dry_run: bool = False, expected_name: str | None = None) -> Result:
    """expected_name verilirse (kesif) etkinlik sayfasindaki ad ona uymadikca beğenilmez.
    Profil adresi verilirse kisinin kendi yazdigi en yeni gonderiyi, gonderi adresi verilirse o gonderiyi beğenir.
    Zaten tepki verilmis gonderiye dokunmaz; 'Gönder', 'Yorum yap', 'Paylaş' butonlarina asla basmaz."""
    action = "like_post"
    is_post = any(p in url for p in POST_PATHS)
    if not _allowed_url(url) or not (is_post or "/in/" in url):
        return _finish(action, url, dry_run, Result("yapilamadi", f"Gecerli bir profil ya da gonderi adresi degil: {url}"))
    target_url = url if is_post else url.split("?")[0].rstrip("/") + "/recent-activity/all/"
    problem = await _goto(target_url, 2000)
    if _auth_wall(page.url):
        raise LinkedInUyari(f"LinkedIn giris/dogrulama sayfasi gosterdi ({page.url.split('?')[0]}). Elle kontrol et.")
    if problem:
        return _finish(action, url, dry_run, Result("yapilamadi", problem))

    main = page.locator("main")
    await _wait_for({"hazir": lambda: _in_top_card(main.get_by_label(REACTION_RX))}, timeout_ms=WAIT_MS)
    await _stop_if_dialog()

    await asyncio.sleep(random.uniform(1.2, 2.5))

    if is_post:
        # Gonderi sayfasinda ilk tepki butonu gonderinin kendisine aittir (yorumlar altta gelir)
        btn, where = await _in_top_card(main.get_by_label(REACTION_RX)), "verilen gönderi"
    else:
        parts = [p.strip() for p in (await page.title()).split("|")]
        name = re.sub(r"^\(\d+\)\s*", "", parts[-2]) if len(parts) >= 3 else ""
        if not name:
            return _finish(action, url, dry_run, Result("yapilamadi", "Etkinlik sayfasında kişinin adı okunamadı."))
        if expected_name and not _same_person(name, expected_name):
            return _finish(action, url, dry_run, Result(
                "yapilamadi", "Açılan etkinlik sayfası seçilen kişiye ait görünmüyor; beğenilmedi."))
        btn, position, skipped = await _find_own_post(page, name)
        where = f"{name} kişisinin en yeni kendi gönderisi (sıra {position}, {skipped} gönderi atlandı)"
        if btn is None:
            return _finish(action, url, dry_run, Result(
                "yapilamadi", f"{name} kişisinin son {MAX_POSTS} etkinliğinde kendi yazdığı gönderi bulunamadı."))
    if btn is None:
        return _finish(action, url, dry_run, Result("yapilamadi", "Gönderide beğen butonu bulunamadı."))

    if await _reaction_state(btn) == "var":
        return _finish(action, url, dry_run, Result("zaten_yapilmis", f"{where}: zaten tepki verilmiş."))
    if dry_run:
        return _finish(action, url, dry_run, Result("prova", f"{where}: beğen butonu bulundu, tıklanmadı."))

    dialogs_before = len(await _dialog_texts())
    notices = await _Notices(page).start()
    await btn.click(timeout=5000)

    async def liked():
        return await _reaction_state(btn) == "var"

    async def new_dialog():
        return len(await _dialog_texts()) > dialogs_before

    seen = await _wait_for({"bildirim": notices.poll, "begenildi": liked, "pencere": new_dialog}, timeout_ms=5000)
    if seen == "pencere":
        raise LinkedInUyari(f"Beğen sonrası beklenmeyen pencere: {(await _dialog_texts())[0]}")
    if seen == "begenildi":
        return _finish(action, url, dry_run, Result("yapildi", f"{where} beğenildi.{await notices.limit_note()}"))
    await _stop_unverified(page, f"{where}: tıklandı ama tepki durumu değişmedi. Tekrar deneme; gönderiye elle bak.", notices)



MSG_OPEN_RX = re.compile(r"^(Message|Mesaj|Mesaj gönder)$")   # "Say hello / Message with Premium" eslesmez
NEW_THREAD = ("Yeni mesaj", "New message")
BUBBLE = '[data-view-name="message-overlay-conversation-bubble-item"]'
MAX_MESSAGE = 2000


SENDER_RX = re.compile(r"^\s*(.+?) profilini göster\s*$|^\s*View (.+?)[’']s profile\s*$")


def _first(n: str) -> str:
    return n.split()[0].casefold() if n.split() else ""


async def _history(bubble, name: str) -> dict:
    """Konusmadaki mesajlar ve gonderenlerin adlari. Mesaj METNI okunmaz.
    Temkinli: iki farkli gonderen varsa ya da bir gonderenin ilk adi kisinin ilk adiyla ayniysa 'karsi taraf yazmis' sayilir."""
    items = bubble.locator('[data-view-name="message-list-item"]')
    senders = set()
    for t in await items.locator("a").all_inner_texts():
        m = SENDER_RX.match(" ".join(t.split()))
        if m:
            senders.add(m.group(1) or m.group(2))
    from_them = len(senders) >= 2 or any(s == name or _first(s) == _first(name) for s in senders)
    return {"items": await items.count(), "senders": len(senders), "from_them": from_them}


def _norm(t: str) -> str:
    return " ".join(t.split()).casefold()


async def _find_bubble(page, name: str):
    """Yalnizca bu kisiye ait sohbet penceresi: basligi (ekranda gorunen metin) kisinin adi olan,
    ya da 'Yeni mesaj' olup adi iceren. Bulunan pencere id'sine sabitlenir (sonradan acilan pencereler karismasin)."""
    target, new = _norm(name), {_norm(x) for x in NEW_THREAD}
    bubbles = page.locator(BUBBLE)
    for i in reversed(range(await bubbles.count())):
        b = bubbles.nth(i)
        if not await b.is_visible():
            continue
        h2 = b.locator("h2").first
        h = _norm(await h2.inner_text()) if await h2.count() else ""
        if h == target or (h in new and target in _norm(await b.inner_text())):
            bid = await b.get_attribute("id")
            return page.locator(f'{BUBBLE}[id="{bid}"]') if bid else b
    return None


async def _bubble_info(page) -> str:
    """Pencere bulunamadiginda tani bilgisi: adres ve acik sohbet pencerelerinin basliklari."""
    out = []
    bubbles = page.locator(BUBBLE)
    for i in range(min(await bubbles.count(), 5)):
        b = bubbles.nth(i)
        h2 = b.locator("h2").first
        h = " ".join((await h2.inner_text()).split())[:40] if await h2.count() else "-"
        out.append(f"{h} ({'görünür' if await b.is_visible() else 'gizli'})")
    return f"adres: {page.url.split('?')[0]}; sohbet pencereleri: {', '.join(out) or 'yok'}"


async def send_message(page, url: str, text: str = "", dry_run: bool = False) -> Result:
    """1. derece baglantiya mesaj gonderir. Karsi taraf daha once yazmissa (ya da bu belirlenemiyorsa)
    GONDERMEZ ve 'insan_gerekli' doner. Prova modunda yazi yazilmaz (LinkedIn taslak olarak saklar)."""
    action = "send_message"
    text = (text or "").strip()
    if not text:
        return _finish(action, url, dry_run, Result("yapilamadi", "Mesaj metni boş."))
    if len(text) > MAX_MESSAGE:
        return _finish(action, url, dry_run, Result("yapilamadi", f"Mesaj {MAX_MESSAGE} karakterden uzun."))
    if not dry_run and _done_today(action) >= DAILY_LIMITS[action]:
        return _finish(action, url, dry_run, Result("yapilamadi", f"Gunluk sinir doldu ({DAILY_LIMITS[action]})."))
    try:
        name = await _open_profile(page, url)
    except (RuntimeError, ValueError) as e:
        return _finish(action, url, dry_run, Result("yapilamadi", str(e)))

    main = page.locator("main")
    opener = main.get_by_role("link", name=MSG_OPEN_RX).or_(main.get_by_role("button", name=MSG_OPEN_RX))
    await _wait_for({"hazir": lambda: _in_top_card(opener)})
    await _stop_if_dialog()
    degree, source = await _degree(page, name)
    if degree is None:
        return _finish(action, url, dry_run, Result(
            "yapilamadi", f"{name}: bağlantı derecesi okunamadı; mesaj gönderilmedi ({await _more_info(page)})."))
    if degree != "1":
        return _finish(action, url, dry_run, Result(
            "yapilamadi", f"{name} 1. derece bağlantın değil (okunan: {degree}, kaynak: {source}); mesaj gönderilmedi."))
    target = await _in_top_card(opener)
    if target is None:
        return _finish(action, url, dry_run, Result("yapilamadi", f"{name} için mesaj butonu bulunamadı."))

    overlay = page.locator(OVERLAY_READY)
    if not await _wait_for({"hazir": lambda: overlay.count()}):
        return _finish(action, url, dry_run, Result(
            "yapilamadi", f"{name}: sayfadaki mesajlaşma kutusu yüklenmedi; yan pencere açılamayacağı için tıklanmadı."))

    notices = await _Notices(page).start()
    await target.click(timeout=5000)   # yalnizca pencereyi acar
    found = {}

    async def bubble_ready():
        b = await _find_bubble(page, name)
        if b is not None and await b.get_by_role("textbox").is_visible():
            found["b"] = b
            return True
        return False

    async def left_page():
        return "/messaging/" in page.url

    seen = await _wait_for({"bildirim": notices.poll, "pencere": bubble_ready, "sayfa": left_page})
    if seen == "sayfa":
        return _finish(action, url, dry_run, Result(
            "yapilamadi", f"{name}: yan pencere yerine tam mesajlaşma sayfası açıldı ({page.url.split('?')[0]}); hiçbir şey yazılmadı."))
    if not seen:
        await _stop_unverified(
            page, f"{name} için mesaj penceresi açılmadı ya da tanınamadı ({await _bubble_info(page)}).", notices)
    bubble = found["b"]
    textbox = bubble.get_by_role("textbox")
    send_btn = bubble.get_by_role("button", name=re.compile(r"^(Gönder|Send)$"))

    header = " ".join((await bubble.locator("h2").first.inner_text()).split())
    if header not in NEW_THREAD:   # konusma var: gecmisin yuklenmesini bekle
        await _wait_for({"gecmis": lambda: _history_loaded(bubble)}, timeout_ms=6000)
    h = await _history(bubble, name)
    if h["from_them"]:
        return _finish(action, url, dry_run, Result("insan_gerekli", f"{name} sana daha önce yazmış; mesaj gönderilmedi, konuşmaya sen bak."))
    if h["items"] and not h["senders"]:
        return _finish(action, url, dry_run, Result("insan_gerekli", f"{name} ile konuşma geçmişi var ama kimin yazdığı okunamadı; mesaj gönderilmedi."))
    if header not in NEW_THREAD and not h["items"]:
        return _finish(action, url, dry_run, Result("insan_gerekli", f"{name} ile konuşma geçmişi yüklenemedi; mesaj gönderilmedi."))

    if dry_run:
        return _finish(action, url, dry_run, Result("prova", f"{name} için mesaj penceresi açıldı, geçmiş temiz; metin yazılmadı."))

    await textbox.fill(text)   # Enter'a basilmaz: ayara gore Enter mesaji gonderebilir
    if not await _wait_for({"aktif": lambda: send_btn.is_enabled()}, timeout_ms=5000):
        await textbox.fill("")
        return _finish(action, url, dry_run, Result("yapilamadi", f"{name}: metin yazıldı ama Gönder aktifleşmedi; metin silindi."))
    if (await _history(bubble, name))["from_them"]:   # yazarken mesaj gelmis olabilir
        await textbox.fill("")
        return _finish(action, url, dry_run, Result("insan_gerekli", f"{name} tam bu sırada yazdı; mesaj gönderilmedi, metin silindi."))

    dialogs_before = len(await _dialog_texts())
    notices = await _Notices(page).start()
    await send_btn.click(timeout=5000)
    snippet = " ".join(text.split())[:40]

    async def delivered():
        box = (await textbox.inner_text()).strip()
        return not box and snippet in " ".join((await bubble.inner_text()).split())

    async def new_dialog():
        return len(await _dialog_texts()) > dialogs_before

    seen = await _wait_for({"bildirim": notices.poll, "gitti": delivered, "pencere": new_dialog})
    if seen == "pencere":
        raise LinkedInUyari(f"Mesaj gönderimi sonrası beklenmeyen pencere: {(await _dialog_texts())[0]}")
    if seen == "gitti":
        return _finish(action, url, dry_run, Result(
            "yapildi", f"{name} kişisine mesaj gönderildi ({len(text)} karakter).{await notices.limit_note()}"))
    await _stop_unverified(
        page, f"{name}: Gönder'e basıldı ama mesaj konuşmada görülmedi. Tekrar gönderme; konuşmaya elle bak.", notices)


async def _history_loaded(bubble) -> bool:
    return await bubble.locator('[data-view-name="message-list-item"]').count() > 0


# ---------------------------------------------------------------- komut satiri

ACTIONS = {"view": view_profile, "connect": send_connection, "follow": follow, "like": like_post,
           "message": send_message, "follow-company": follow_company}


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=ACTIONS)
    ap.add_argument("url")
    ap.add_argument("--dry-run", action="store_true", help="son tıklamadan önce dur")
    ap.add_argument("--text", help="message için gönderilecek metin")
    args = ap.parse_args()
    if args.action == "message" and not (args.text or "").strip():
        ap.error("message için --text gerekli")
    if args.action == "follow-company":
        try:
            company_root(args.url)
        except ValueError as e:
            ap.error(str(e))
    else:
        is_post = args.action == "like" and any(p in args.url for p in POST_PATHS)
        if not _allowed_url(args.url) or not ("/in/" in args.url or is_post):
            ap.error(f"gecerli bir LinkedIn profil adresi degil: {args.url}")

    await session.start()
    try:
        fn = ACTIONS[args.action]
        if args.action == "view":
            result = await fn(session.page, args.url)
        elif args.action == "message":
            result = await fn(session.page, args.url, args.text, dry_run=args.dry_run)
        else:
            result = await fn(session.page, args.url, dry_run=args.dry_run)
    except LinkedInUyari as e:
        _log(ACTIONS[args.action].__name__, {"url": args.url}, f"durdu: {e}")
        print(f"[DUR] {e}")
        sys.exit(2)
    except ValueError as e:
        print(f"[HATA] {e}")
        sys.exit(1)
    except Exception as e:   # beklenmeyen hata da loga gecsin (sonradan inceleyebilmek icin)
        _log(ACTIONS[args.action].__name__, {"url": args.url}, f"hata: {type(e).__name__}: {str(e)[:500]}")
        raise
    finally:
        await session.stop()

    print(f"[{result.status.upper()}] {result.detail}")
    if args.action == "view":
        print(result.data["text"][:600] + (" ..." if len(result.data["text"]) > 600 else ""))
    sys.exit(0 if result.status in ("yapildi", "zaten_yapilmis", "prova") else 3 if result.status == "insan_gerekli" else 1)


if __name__ == "__main__":
    asyncio.run(main())
