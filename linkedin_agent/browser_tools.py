"""Asama 2: Agent'in 'elleri'. Agent dunyaya sadece bu araclarla dokunabilir."""
import asyncio
import json
import re
import time
from pathlib import Path
from urllib.parse import quote, urlparse, urlsplit

from langchain_core.tools import tool
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

STATE_FILE = "linkedin_state.json"
MAX_ACTIONS_PER_RUN = 30          # bir calistirmada en fazla 30 arac cagrisi
MAX_TEXT = 4000                   # LLM'e gonderilecek en fazla metin
MAX_LOG = 8000                    # logs/actions.jsonl kaydinda sonuc basina en fazla metin
MAX_LIST = 8000                   # list_clickables ciktisi icin en fazla metin
# Onay istemeden tiklanabilen zararsiz ogeler. Burada OLMAYAN her sey insan onayi ister;
# boylece unutulan bir kelime guvenlik acigi yaratmaz.
SAFE_CLICKS = {"daha fazla", "daha fazla göster", "daha az göster", "ileri", "sonraki", "önceki",
               "show more", "see more", "show less", "next", "previous"}
BLOCKED_PATHS = ("logout", "/redir/", "/safety/go")   # oturumu kapatan / disari yonlendiren adresler
LOG_FILE = Path("logs/actions.jsonl")
# Acik pencereler (orn. "Not ekle / Notsuz gonder") <main> disinda cizilebilir
DIALOG_SELECTOR = ('[role="dialog"]:visible, [role="alertdialog"]:visible, '
                   '[aria-modal="true"]:visible, dialog[open]:visible')


class BrowserSession:
    def __init__(self):
        self.pw = None
        self.browser = None
        self.page = None
        self.lock = asyncio.Lock()   # ayni anda tek islem
        self.action_count = 0
        self.clicked = set()         # bu calistirmada tiklanan/reddedilen ogeler

    async def start(self, headless: bool = False):
        self.pw = await async_playwright().start()
        # slow_mo: her islemi yavaslatir ki tarayicida ne oldugunu gozlerinle izleyebilesin
        self.browser = await self.pw.chromium.launch(headless=headless, slow_mo=250)
        context = await self.browser.new_context(storage_state=STATE_FILE)
        self.page = await context.new_page()

    async def stop(self):
        if self.browser:
            await self.browser.close()
        if self.pw:
            await self.pw.stop()


session = BrowserSession()


def _log(tool_name: str, args: dict, result: str):
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"d": time.strftime("%Y-%m-%d"), "t": time.strftime("%H:%M:%S"), "tool": tool_name,
                            "args": args, "result": result[:MAX_LOG]}, ensure_ascii=False) + "\n")


def _budget_exceeded() -> bool:
    session.action_count += 1
    return session.action_count > MAX_ACTIONS_PER_RUN


def _allowed_url(url: str) -> bool:
    """Sadece gercek linkedin.com adresleri (ve alt alan adlari). 'linkedin.com' yazisinin
    adreste gecmesi yetmez; ornegin linkedin.com.baska.site reddedilir."""
    if re.search(r"[\\\s]", url):   # tarayici ile urlparse'in farkli yorumladigi karakterler
        return False
    try:
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    if parts.scheme != "https" or not (host == "linkedin.com" or host.endswith(".linkedin.com")):
        return False
    return not any(b in parts.path.lower() for b in BLOCKED_PATHS)


def _is_safe_click(text: str) -> bool:
    # Python'un lower() islevi Turkce I/İ harflerini yanlis cevirir; once elle duzelt
    text = text.replace("İ", "i").replace("I", "ı").lower()
    return " ".join(text.split()).strip(" .…") in SAFE_CLICKS


def _clean(text: str) -> str:
    return re.sub(r"\n\s*\n+", "\n", text).strip()[:MAX_TEXT]


ERROR_MARKERS = ["Böyle bir sayfa yok", "This page doesn’t exist", "This page doesn't exist", "Page not found"]


AUTH_PATH_RX = re.compile(r"^/(login|uas/|authwall|checkpoint)")


def _auth_wall(url: str) -> bool:
    """Giris/dogrulama sayfasi mi? Sadece adres YOLUNUN basina bakar: /company/loginsoft/ gibi adresler eslesmez."""
    return bool(AUTH_PATH_RX.match(urlsplit(url).path))


async def _page_problem() -> str | None:
    """Acik sayfa bir hata ya da giris sayfasiysa aciklama dondurur, degilse None."""
    url = session.page.url
    if not _allowed_url(url):
        try:
            await session.page.goto("about:blank")   # dis sayfanin icerigi okunamasin
        except PlaywrightError:
            pass
        return "HATA: Sayfa izin verilen LinkedIn adreslerinin disina cikti, kapatildi. Bu adrese tekrar gitme."
    if _auth_wall(url):
        return ("HATA: LinkedIn giris/dogrulama sayfasina yonlendirdi. Oturum gecersiz olabilir. "
                "Gorevi durdur ve bunu raporla.")
    body = await session.page.locator("body").inner_text()
    if any(m in body for m in ERROR_MARKERS):
        return ("HATA: Sayfa bulunamadi (LinkedIn 'Boyle bir sayfa yok' dedi). Adres yanlis. "
                "Adres tahmin etme; sadece arac ciktilarinda gordugun linkleri kullan.")
    return None


async def _goto(url: str, wait_ms: int) -> str | None:
    """Adrese gider. Sorun varsa HATA metni, yoksa None dondurur; hic exception firlatmaz."""
    try:
        await session.page.goto(url, wait_until="domcontentloaded")
        try:   # takilan bir gorsel/istek yuzunden 30 sn bekleme: icerik hazirsa devam et
            await session.page.wait_for_load_state("load", timeout=8000)
        except PlaywrightTimeoutError:
            pass
        await session.page.wait_for_timeout(wait_ms)
        return await _page_problem()
    except PlaywrightError as e:
        return f"HATA: Sayfa yuklenemedi ({type(e).__name__}: {e.message.splitlines()[0][:150]})."


async def _open_dialogs() -> list:
    """Ekranda acik olan pencereler, en ustteki (en son acilan) basta."""
    return list(reversed(await session.page.locator(DIALOG_SELECTOR).all()))


@tool
async def open_url(url: str) -> str:
    """Verilen adresi acar. Sadece linkedin.com adresleri kabul edilir.
    Bir profile gitmek icin search_people ciktisindaki 'Profil:' linkini kullan; adres tahmin etme.
    Sayfa bulunamazsa HATA dondurur."""
    async with session.lock:
        if _budget_exceeded():
            return "DUR: Bu calistirmadaki islem limiti doldu. Gorevi bitir ve ozet ver."
        if not _allowed_url(url):
            result = ("HATA: Bu adrese izin yok. Sadece https://www.linkedin.com/... adreslerine "
                      "gidebilirsin (cikis ve dis yonlendirme adresleri haric).")
        else:
            problem = await _goto(url, 1500)
            result = problem or f"Sayfa acildi: {await session.page.title()}"
        _log("open_url", {"url": url}, result)
        return result


@tool
async def read_page() -> str:
    """Acik sayfanin ana icerigindeki gorunur metni dondurur. Acik bir pencere varsa onu en basta verir.
    Sayfada ne oldugunu anlamak icin, bir islem yapmadan once kullan."""
    async with session.lock:
        if _budget_exceeded():
            return "DUR: Bu calistirmadaki islem limiti doldu. Gorevi bitir ve ozet ver."
        main = session.page.locator("main")
        if await main.count():
            text = await main.first.inner_text()
        else:
            text = await session.page.locator("body").inner_text()
        for dialog in await _open_dialogs():
            text = f"[ACIK PENCERE]\n{await dialog.inner_text()}\n[PENCERE SONU]\n{text}"
        result = _clean(text)
        _log("read_page", {}, result)
        return result


LIST_ELEMENTS_JS = """
({ dialog, start }) => {
  const root = dialog || document.querySelector('main') || document.body;
  const here = location.href.split(/[?#]/)[0].replace(/\\/$/, '');
  const actions = [];   // butonlar + buton gibi davranan linkler: once bunlar listelenir
  const links = [];
  const seen = new Set();
  for (const el of root.querySelectorAll('button, a[href]')) {
    if (el.hasAttribute('data-agent-id')) continue;   // pencerede zaten listelendi
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none') continue;
    const text = (el.innerText || '').replace(/\\s+/g, ' ').trim();
    const label = (el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
    if (!text && !label) continue;
    const isLink = el.tagName === 'A';
    const href = isLink ? el.href.split('?')[0] : '';
    if (isLink) {
      // Sadece adresi, yazisi VE etiketi ayni olan linkler tekrardir. LinkedIn'de
      // "Baglanti kur" linki profilin kendi adresini tasiyabilir; adrese bakmak yetmez.
      const key = [href, text, label].join('|');
      if (seen.has(key)) continue;
      seen.add(key);
    }
    const isAction = !isLink || href.split('#')[0].replace(/\\/$/, '') === here;
    (isAction ? actions : links).push({ el, kind: isLink ? 'link' : 'buton',
      text: text.slice(0, 80), label: label.slice(0, 120), href });
  }
  return [...actions, ...links].map(({ el, ...item }, i) => {
    el.setAttribute('data-agent-id', String(start + i + 1));
    return { id: start + i + 1, window: !!dialog, ...item };
  });
}
"""


@tool
async def list_clickables() -> str:
    """Sayfadaki gorunur buton ve linkleri NUMARALI olarak listeler (once butonlar).
    Acik bir pencere varsa onun ogeleri en basta [PENCERE] isaretiyle gelir.
    Her ogenin yazisini, varsa erisilebilirlik etiketini (kime/neye ait oldugunu) ve
    linklerin adresini gosterir. Sayfa degistiyse
    (yeni sayfa acildiysa veya tiklandiysa) listeyi yeniden cagir."""
    async with session.lock:
        if _budget_exceeded():
            return "DUR: Bu calistirmadaki islem limiti doldu. Gorevi bitir ve ozet ver."
        # Eski numaralari sil (Playwright secicisi golge DOM'un icine de ulasir)
        await session.page.locator("[data-agent-id]").evaluate_all(
            "els => els.forEach(e => e.removeAttribute('data-agent-id'))")
        items = []
        for dialog in await _open_dialogs():
            items += await session.page.evaluate(
                LIST_ELEMENTS_JS, {"dialog": await dialog.element_handle(), "start": len(items)})
        items += await session.page.evaluate(LIST_ELEMENTS_JS, {"dialog": None, "start": len(items)})
        if not items:
            result = "Gorunur buton veya link bulunamadi."
        else:
            lines, size = [], 0
            for it in items:
                mark = "[PENCERE] " if it["window"] else ""
                line = f"[{it['id']}] {mark}{it['kind']} \"{it['text'] or '-'}\""
                if it["label"] and it["label"] != it["text"]:
                    line += f" (etiket: {it['label']})"
                if it["href"]:
                    line += f" -> {it['href']}"
                size += len(line) + 1
                if size > MAX_LIST:   # sessizce kesme; modele eksik oldugunu soyle
                    lines.append(f"(Liste uzun: {len(items) - len(lines)} oge daha gosterilmedi.)")
                    break
                lines.append(line)
            result = "\n".join(lines)
        _log("list_clickables", {}, result)
        return result


EXTRACT_RESULTS_JS = """
() => {
  const root = document.querySelector('main') || document.body;
  const seenUrls = new Set();
  const seenCards = new Set();
  const results = [];
  for (const a of root.querySelectorAll('a[href*="/in/"]')) {
    const url = a.href.split('?')[0].replace(/\\/$/, '');
    let card = a.closest('li');
    if (!card) {
      card = a;
      for (let i = 0; i < 6 && card.parentElement && card.innerText.length < 80; i++) {
        card = card.parentElement;
      }
    }
    if (seenUrls.has(url) || seenCards.has(card)) continue;
    seenUrls.add(url);
    seenCards.add(card);
    const text = card.innerText.replace(/\\s+/g, ' ').trim().slice(0, 300);
    results.push({ url, text });
  }
  return results;
}
"""


@tool
async def search_people(keywords: str) -> str:
    """LinkedIn'de kisi aramasi yapar. Her kisi icin kart bilgisini (isim, baslik, konum)
    ve 'Profil:' satirinda profil linkini dondurur. Ornek: 'Data Scientist Konya'.
    Sonuc yoksa 'Sonuc bulunamadi' der; bu da gecerli bir sonuctur."""
    async with session.lock:
        if _budget_exceeded():
            return "DUR: Bu calistirmadaki islem limiti doldu. Gorevi bitir ve ozet ver."
        url = f"https://www.linkedin.com/search/results/people/?keywords={quote(keywords)}"
        problem = await _goto(url, 2000)
        if problem:
            _log("search_people", {"keywords": keywords}, problem)
            return problem
        items = await session.page.evaluate(EXTRACT_RESULTS_JS)
        if items:
            lines = [f"{i}. {it['text']}\n   Profil: {it['url']}" for i, it in enumerate(items, 1)]
            result = (f"{len(items)} sonuc (sadece ilk sayfa):\n" + "\n".join(lines))[:MAX_TEXT]
        else:
            main = session.page.locator("main")
            text = await (main.first if await main.count() else session.page.locator("body")).inner_text()
            result = _clean(text)
        _log("search_people", {"keywords": keywords}, result)
        return result


@tool
async def click_element(element_id: int) -> str:
    """list_clickables ciktisindaki numarasi verilen ogeye tiklar. Cogu tiklama kullanici onayi ister;
    baska bir sayfaya gitmek icin tiklamak yerine linkin adresini open_url'e ver.
    Tiklamadan once ogenin etiketinden dogru kisiye/ogeye ait oldugunu kontrol et."""
    async with session.lock:
        if _budget_exceeded():
            return "DUR: Bu calistirmadaki islem limiti doldu. Gorevi bitir ve ozet ver."
        el = session.page.locator(f'[data-agent-id="{element_id}"]')
        if await el.count() == 0:
            result = (f"HATA: {element_id} numarali oge yok. Sayfa degismis olabilir; "
                      "list_clickables'i yeniden cagir.")
            _log("click_element", {"element_id": element_id}, result)
            return result
        text = (await el.first.inner_text()).strip()
        label = (await el.first.get_attribute("aria-label") or "").strip()
        description = f"'{text}'" + (f" (etiket: {label})" if label and label != text else "")
        # Pencere icindeki butonlarin (orn. "Gonder") kime ait oldugu onayda gorunsun
        window = await el.first.evaluate(
            "e => { const d = e.closest('[role=dialog],[role=alertdialog],[aria-modal=true],dialog');"
            " return d ? d.innerText.replace(/\\s+/g, ' ').trim().slice(0, 150) : ''; }")
        if window:
            description += f" [pencere: {window}]"
        safe = _is_safe_click(text)
        key = (session.page.url.split("?")[0], text, label)
        if not safe and key in session.clicked:
            result = (f"HATA: {description} bu calistirmada zaten denendi. Tekrar tiklanmaz; "
                      "list_clickables/read_page ile sonucu kontrol et ya da raporla.")
            _log("click_element", {"element_id": element_id, "target": description}, result)
            return result
        # Kod seviyesinde guvenlik 1: LinkedIn disina cikan linke hic tiklama
        href = await el.first.evaluate("e => { const a = e.closest('a[href]'); return a ? a.href : ''; }")
        if href.lower().startswith("http") and not _allowed_url(href):
            result = f"HATA: {description} izin verilmeyen bir adrese gidiyor ({href[:150]}). Tiklanmadi."
            _log("click_element", {"element_id": element_id, "target": description}, result)
            return result
        # Kod seviyesinde guvenlik 2: zararsiz listesinde olmayan her tiklama insan onayi ister
        if not safe:
            answer = await asyncio.to_thread(
                input, f"\n[ONAY] Agent su ogeye tiklamak istiyor: {description}\nIzin var mi? (e/h): ")
            if answer.strip().lower() != "e":
                session.clicked.add(key)
                result = "Kullanici bu tiklamayi reddetti. Tekrar deneme, durumu raporla."
                _log("click_element", {"element_id": element_id, "target": description}, result)
                return result
        log_args = {"element_id": element_id, "target": description}
        dialogs_before = len(await _open_dialogs())
        try:
            await el.first.click(timeout=5000)
        except PlaywrightError as e:
            log_args["error"] = e.message[:2000]   # neyin engelledigi logda gorunsun
            if "click action done" in e.message:   # tiklama yapildi, sonrasi zaman asimina ugradi
                session.clicked.add(key)
            result = f"HATA: Tiklanamadi ({description}): {type(e).__name__}."
            if "intercepts pointer events" in e.message:
                result += " Baska bir pencere ya da oge ustunu kapatiyor; list_clickables'i cagir."
        else:
            session.clicked.add(key)
            try:
                await session.page.wait_for_timeout(1500)
                problem = await _page_problem()
            except PlaywrightError:
                # Tiklama gerceklesti; "tiklanamadi" dersek agent ayni istegi ikinci kez gonderebilir
                problem = "Tiklandi ama sonuc dogrulanamadi. Tekrar tiklama; read_page ile kontrol et."
            result = problem or f"Tiklandi: {description}. Sayfa degismis olabilir; gerekirse list_clickables'i yeniden cagir."
            try:
                if not problem and len(await _open_dialogs()) > dialogs_before:
                    result = (f"Tiklandi: {description}. Bir pencere acildi; islem henuz tamamlanmamis "
                              "olabilir. list_clickables ile penceredeki secenekleri gor.")
            except PlaywrightError:
                pass
        _log("click_element", log_args, result)
        return result


READ_ONLY_TOOLS = [open_url, read_page, list_clickables, search_people]
ALL_TOOLS = READ_ONLY_TOOLS + [click_element]
