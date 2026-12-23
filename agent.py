"""Agent giris noktasi.

Plan modu (varsayilan, 6. adim): komuttaki TEK profil icin yapay zeka bir plan ve gerekiyorsa mesaj
taslagi cikarir; plani kod denetler, sen bir kez onaylarsin, sonra sabit islemler (actions.py) calisir.
  python agent.py "https://www.linkedin.com/in/<kisi> takip et ve son gonderisini begen"
  python agent.py "https://www.linkedin.com/in/<kisi> baglanti istegi at" --dry-run
  python agent.py "https://www.linkedin.com/in/<kisi> gecen haftaki etkinlik icin tesekkur mesaji gonder"
  python agent.py "https://www.linkedin.com/company/<sirket>/ sayfasini takip et" [--dry-run]

Kesif modu (komutta adres yoksa; su an sirket takibi):
  python agent.py "Ravelos'u takip et" [--dry-run]
  python agent.py "Istanbul'daki 2 buyuk teknoloji sirketini takip et" [--dry-run]
  -> model hedefi cikarir, kod TEK bir sirket aramasi yapar (filtreler kesif_ayarlari.json'dan),
     sirketleri secer, sen bir kez onaylarsin (e / h / "2,3 hariç").

Serbest mod (eski agent: arama, sayfa okuma; tiklama her seferinde ayri onayla):
  python agent.py --serbest "Data Scientist Konya aramasi yap, ilk 3 kisiyi listele"
  python agent.py --serbest --allow-click "..."
"""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.middleware import wrap_model_call, wrap_tool_call
from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from playwright.async_api import Error as PlaywrightError

from actions import DAILY_LIMITS, LinkedInUyari, Result, _done_today, follow_company, view_company, view_profile
from browser_tools import ALL_TOOLS, READ_ONLY_TOOLS, _log, session
from discovery import (MAX_COMPANIES, Eleme, FilterChanged, Hedef, Secim, SektorSecimi, Selection, build_criteria,
                       card_record, cards_for_model, code_exclusions, decide, finalize_keywords, format_criteria_plan,
                       format_discovery, learned_entry, load_settings, location_fallback, match_by_name,
                       parse_exclusions, resolve_filter, save_settings, search_companies, sector_fallback,
                       select_companies, settings_for_prompt, use_location, use_sector)
from planner import (MAX_DRAFT, URL_RX, Plan, check_company_plan, check_plan, execute, extract_urls,
                     format_plan)
from prompts import ELEME_PROMPT, KESIF_PROMPT, PLANNER_PROMPT, SECIM_PROMPT, SEKTOR_PROMPT, build_system_prompt

RUNS_FILE = Path("logs/runs.jsonl")


@wrap_model_call
async def one_tool_at_a_time(request, handler):
    """Modelin ayni anda birden fazla arac cagirmasini API seviyesinde kapatir.
    Boylece bir aracin sonucuna bagli olan ikinci arac, ilkinden once calisamaz."""
    settings = {**request.model_settings, "parallel_tool_calls": False}
    return await handler(request.override(model_settings=settings))


@wrap_tool_call
async def browser_errors_as_text(request, handler):
    """Beklenmeyen tarayici hatasinda programi dusurmek yerine modele HATA metni dondurur."""
    try:
        return await handler(request)
    except PlaywrightError as e:
        return ToolMessage(
            content=f"HATA: Tarayici hatasi ({type(e).__name__}: {e.message.splitlines()[0][:150]}).",
            tool_call_id=request.tool_call["id"], name=request.tool_call["name"], status="error")


def _short(text: str, limit: int = 300) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit] + " ..."


def show(update: dict, stats: dict):
    """Her adimi okunur sekilde basar; modelin sifreli dusunme bloklarini gizler."""
    for node, data in update.items():
        if not data or "messages" not in data:
            continue
        for msg in data["messages"]:
            if msg.type == "ai":
                usage = getattr(msg, "usage_metadata", None) or {}
                stats["input_tokens"] += usage.get("input_tokens", 0)
                stats["output_tokens"] += usage.get("output_tokens", 0)
                if msg.text.strip():
                    print(f"\n[AGENT] {msg.text.strip()}")
                for tc in msg.tool_calls:
                    stats["tool_calls"] += 1
                    args = ", ".join(f"{k}={v!r}" for k, v in tc["args"].items())
                    print(f"\n[ARAC CAGRISI #{stats['tool_calls']}] {tc['name']}({args})")
            elif msg.type == "tool":
                print(f"[ARAC SONUCU] {_short(msg.content)}")


def _ask(question: str, lower: bool = True) -> str:
    try:
        answer = input(question).strip()
    except EOFError:
        return ""
    return answer.lower() if lower else answer


async def _approve(checked, show) -> bool:
    """Tek onay. Plan mesaj iceriyorsa 'd' ile metin elle degistirilebilir (sonra plan yeniden gosterilir)."""
    has_msg = "message" in checked.steps
    while True:
        options = "e: evet / h: hayır" + (" / d: mesajı düzenle" if has_msg else "")
        answer = await asyncio.to_thread(_ask, f"Bu planı onaylıyor musun? [{options}]: ")
        if answer in ("e", "evet"):
            return True
        if answer == "d" and has_msg:
            text = await asyncio.to_thread(_ask, "Yeni mesaj metni (tek satır; alt satır için \\n yaz): ", False)
            text = text.replace("\\n", "\n").strip()
            if not text or len(text) > MAX_DRAFT:
                print(f"Metin boş olamaz ve {MAX_DRAFT} karakteri geçemez; taslak değişmedi.")
                continue
            checked.message = text
            show()
            continue
        return False


async def run_plan(command: str, dry_run: bool):
    """Profili (ya da sirket sayfasini) oku -> plan -> kod denetimi -> tek onay -> uygula.
    Her calistirma logs/runs.jsonl'e yazilir. Komutta adres yoksa kesif moduna gecer."""
    if not URL_RX.search(command):
        return await run_discovery(command, dry_run)
    load_dotenv()
    try:
        kind, target_url, post_url = extract_urls(command)
    except ValueError as e:
        print(f"[HATA] {e}")
        sys.exit(1)
    model_name = os.getenv("MODEL", "anthropic:claude-haiku-5-5")
    planner = init_chat_model(model_name, max_tokens=8000).with_structured_output(
        Plan, method="json_schema", include_raw=True)

    started = time.time()
    record = {"mode": "plan", "target": kind, "model": model_name, "task": command, "dry_run": dry_run,
              "status": "yarida kesildi", "input_tokens": 0, "output_tokens": 0}
    print(f"[KOMUT] {command}")
    try:
        await session.start()
        if kind == "company":
            view = await view_company(session.page, target_url)
        else:
            view = await view_profile(session.page, target_url)
        if view.status != "yapildi":
            record["status"] = f"{'sirket sayfasi' if kind == 'company' else 'profil'} acilamadi: {view.detail}"
            print(f"[YAPILAMADI] {view.detail}")
            return
        name, degree, following = view.data["name"], view.data.get("degree"), view.data.get("following")
        if kind == "company":
            print(f"[SIRKET] {name} ({following or 'takip durumu okunamadi'}) okundu, plan hazirlaniyor...")
            about = (f"Hedef: SIRKET sayfasi\nSirket: {name}\nTakip durumu: {following or 'okunamadi'}\n"
                     f"<sirket>\n{view.data['text']}\n</sirket>")
        else:
            print(f"[PROFIL] {name} ({degree or '?'}. derece) okundu, plan hazirlaniyor...")
            about = (f"Hedef: KISI profili\nKisi: {name}\nBaglanti derecesi: {degree or 'okunamadi'}\n"
                     f"<profil>\n{view.data['text']}\n</profil>")

        out = await planner.ainvoke([SystemMessage(PLANNER_PROMPT), HumanMessage(f"Komut: {command}\n\n{about}")])
        usage = getattr(out.get("raw"), "usage_metadata", None) or {}
        record["input_tokens"], record["output_tokens"] = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        plan = out.get("parsed")
        if plan is None:
            record["status"] = f"plan uretilemedi: {_short(out.get('parsing_error'), 200)}"
            print(f"[HATA] Plan uretilemedi: {_short(out.get('parsing_error'), 200)}")
            return

        if kind == "company":
            checked = check_company_plan(plan, following, dry_run)
        else:
            checked = check_plan(plan, degree, dry_run)
        record.update(plan=checked.steps, message_len=len(checked.message), dropped=checked.dropped)
        show = lambda: print(format_plan(name, degree, plan.anlasilan, checked, post_url, dry_run, kind, following))
        show()
        if not checked.steps:
            record["status"] = "yapilacak islem yok"
            return
        draft = checked.message
        if not await _approve(checked, show):
            record["status"] = "reddedildi"
            print("Plan reddedildi; hiçbir işlem yapılmadı.")
            return
        record.update(message_len=len(checked.message), message_edited=checked.message != draft)

        results = await execute(session.page, target_url, post_url, checked, dry_run, kind)
        record["results"] = [[step, r.status] for step, r in results]
        record["status"] = "durdu" if any(r.status == "durdu" for _, r in results) else "tamamlandi"
    except LinkedInUyari as e:
        record["status"] = f"durdu: {_short(e, 200)}"
        print(f"[DUR] {e}")
    except Exception as e:
        record["status"] = f"hata: {type(e).__name__}: {_short(e, 200)}"
        raise
    finally:
        try:
            await session.stop()
        finally:
            _save_record(record, started)


def _save_record(record: dict, started: float):
    record["duration_s"] = round(time.time() - started, 1)
    print(f"\n[OZET] {record['status']} | {record['input_tokens']} girdi + {record['output_tokens']} cikti token"
          f" | {record['duration_s']} sn")
    RUNS_FILE.parent.mkdir(exist_ok=True)
    with RUNS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), **record}, ensure_ascii=False) + "\n")


async def _structured(llm, schema, system: str, human: str, record: dict):
    """Yapilandirilmis model cagrisi; token sayilarini kayda ekler. Ayristirilamazsa (None, hata) doner."""
    out = await llm.with_structured_output(schema, method="json_schema", include_raw=True).ainvoke(
        [SystemMessage(system), HumanMessage(human)])
    usage = getattr(out.get("raw"), "usage_metadata", None) or {}
    record["input_tokens"] += usage.get("input_tokens", 0)
    record["output_tokens"] += usage.get("output_tokens", 0)
    return out.get("parsed"), out.get("parsing_error")


async def _approve_company(numbers: set[int], allow_yes: bool):
    """Kesif onayi. allow_yes: 'e' gecerli mi (belirsiz eslesmede degil). Doner: 'e', secilen kart numarasi ya da None.
    Numara yazmak o karti secmek VE takip etmeyi onaylamak demektir; sadece gosterilen numaralar kabul edilir."""
    shown = ", ".join(str(n) for n in sorted(numbers))
    options = ("e: evet / " if allow_yes else "") + "h: hayır" + (f" / {shown}: o şirketi seç ve takip et" if shown else "")
    while True:
        answer = await asyncio.to_thread(_ask, f"Bu planı onaylıyor musun? [{options}]: ")
        if answer in ("e", "evet"):
            if allow_yes:
                return "e"
            print("Eşleşme belirsiz: 'e' yerine takip edilecek şirketin numarasını yaz (ya da h).")
            continue
        if answer.isdigit():
            if int(answer) in numbers:
                return int(answer)
            print(f"Geçersiz numara; şunlardan biri olmalı: {shown}.")
            continue
        return None


async def run_discovery(command: str, dry_run: bool):
    """Kesif modu (komutta adres yok). Model komutu hedef tanimina cevirir, sonra hedef turune gore:
    - adi_verilen_sirket : tek sirket aramasi -> kart secimi -> tek onay -> follow_company
    - olcute_gore_sirket : tek filtreli sirket aramasi -> model eler -> kod secer -> tek onay -> sirket sirket takip
    Diger komutlar henuz desteklenmiyor (tarayici acilmaz)."""
    load_dotenv()
    model_name = os.getenv("MODEL", "anthropic:claude-haiku-5-5")
    llm = init_chat_model(model_name, max_tokens=4000)
    settings = load_settings()
    started = time.time()
    record = {"mode": "kesif", "model": model_name, "task": command, "dry_run": dry_run,
              "status": "yarida kesildi", "input_tokens": 0, "output_tokens": 0}
    print(f"[KOMUT] {command}")
    try:
        prompt = KESIF_PROMPT.replace("{ayarlar}", settings_for_prompt(settings))
        hedef, err = await _structured(llm, Hedef, prompt, f"Komut: {command}", record)
        if hedef is None:
            record["status"] = f"hedef cikarilamadi: {_short(err, 200)}"
            print(f"[HATA] Komut anlasilamadi: {_short(err, 200)}")
            return
        record["hedef"] = hedef.model_dump(exclude={"anlasilan", "notlar"}, exclude_none=True)
        name = " ".join((hedef.sirket_adi or "").split())
        if hedef.tur == "adi_verilen_sirket" and name and len(name) <= 80 and not URL_RX.search(name):
            await _named_company(llm, command, hedef, name, dry_run, record)
        elif hedef.tur == "olcute_gore_sirket":
            await _criteria_companies(llm, hedef, settings, dry_run, record)
        else:
            record["status"] = "desteklenmeyen kesif"
            print(f"[KESIF] Anlaşılan: {hedef.anlasilan}")
            print("Bu tür komut henüz desteklenmiyor. Adres vermeden şu an çalışanlar: adı verilen TEK bir şirketi "
                  "takip etme (\"Ravelos'u takip et\") ve ölçüte göre şirket bulup takip etme (\"İstanbul'daki 2 "
                  "büyük teknoloji şirketini takip et\"). Hiçbir sayfa açılmadı.")
            for n in hedef.notlar:
                print(f"  - {n}")
    except LinkedInUyari as e:
        record["status"] = f"durdu: {_short(e, 200)}"
        print(f"[DUR] {e}")
    except RuntimeError as e:   # arama sayfasi acilamadi, filtreler degisti vb.
        record["status"] = f"yapilamadi: {_short(e, 200)}"
        print(f"[YAPILAMADI] {e}")
    except Exception as e:
        record["status"] = f"hata: {type(e).__name__}: {_short(e, 200)}"
        raise
    finally:
        try:
            await session.stop()   # baslamamis oturumda bir sey yapmaz
        finally:
            _save_record(record, started)


async def _named_company(llm, command: str, hedef, name: str, dry_run: bool, record: dict):
    """Adi verilen TEK sirket: arama -> (kod | model | kullanici) secim -> tek onay -> follow_company."""
    print(f"[KESIF] Anlaşılan: {hedef.anlasilan} | aranacak şirket: {name}")
    await session.start()
    cards = await search_companies(session.page, name)
    record["arama"] = {"kelime": name, "kart_sayisi": len(cards)}
    if not cards:
        record["status"] = "sonuc yok"
        print(f"[SONUC YOK] '{name}' için şirket bulunamadı. Arama genişletilmedi; adı kontrol et.")
        return

    exact = match_by_name(name, cards)
    sel = None
    if len(exact) != 1:   # tek birebir eslesme yoksa model TUM kartlari gorur (birebir olanlar isaretli)
        sel, _ = await _structured(
            llm, Secim, SECIM_PROMPT,
            f"Istenen sirket: {name}\nKomut: {command}\n<kartlar>\n{cards_for_model(cards, exact)}\n</kartlar>",
            record)
    choice = decide(cards, exact, sel)
    if choice is None:
        record["status"] = "uygun sirket yok"
        reason = sel.gerekce.strip().rstrip(".") if sel and sel.gerekce else ""
        print(f"[SONUC YOK] Aramada '{name}' ile eşleşen bir şirket seçilemedi{': ' + reason if reason else ''}. Bulunanlar:")
        for c in cards[:5]:
            print(f"  {c.no}. {c.summary()}  {c.url}")
        print("Şirketin tam adıyla ya da sayfa adresiyle (/company/...) tekrar çalıştır.")
        return

    plan = Plan(anlasilan=hedef.anlasilan, islemler=hedef.islemler, mesaj=None, notlar=hedef.notlar)
    checked = check_company_plan(plan, choice.card.following if choice.card else None, dry_run)
    record.update(eslesme=choice.how, adaylar=[c.no for c in choice.candidates], plan=checked.steps,
                  dropped=checked.dropped, secen="kod" if choice.how.startswith("ad birebir aynı") else
                  "model" if choice.card else "belirsiz")
    if choice.card:
        record["secim"] = card_record(choice.card)
    print(format_discovery(choice, hedef.anlasilan, checked, dry_run))
    if not checked.steps:
        record["status"] = "yapilacak islem yok"
        return
    answer = await _approve_company({c.no for c in choice.candidates}, allow_yes=not choice.ambiguous)
    if answer is None:
        record["status"] = "reddedildi"
        print("Plan reddedildi; hiçbir işlem yapılmadı.")
        return
    chosen = choice.card
    if answer != "e":   # kullanici numarayla secti: o kartin durumuna gore plan yeniden denetlenir
        chosen = next(c for c in choice.candidates if c.no == answer)
        checked = check_company_plan(plan, chosen.following, dry_run)
        record.update(secim=card_record(chosen), secen="kullanici", plan=checked.steps, dropped=checked.dropped)
        print(f"[SECIM] {chosen.no}. {chosen.name} ({chosen.location or 'merkez yok'}) seçildi.")
        if not checked.steps:
            record["status"] = "yapilacak islem yok"
            print("Yapılacak işlem yok: " + "; ".join(checked.dropped))
            return
    results = await execute(session.page, chosen.url, None, checked, dry_run, "company")
    record["results"] = [[step, r.status] for step, r in results]
    record["status"] = "durdu" if any(r.status == "durdu" for _, r in results) else "tamamlandi"


async def _approve_list(size: int):
    """Coklu plan onayi: 'e' -> bos kume (hepsi), '2,4 hariç' -> haric tutulacak plan numaralari, digerleri -> None."""
    while True:
        answer = await asyncio.to_thread(
            _ask, "Bu planı onaylıyor musun? [e: evet / h: hayır / örnek: 2,3 hariç]: ")
        if answer in ("e", "evet"):
            return set()
        if "hari" in answer:
            nums = parse_exclusions(answer, size)
            if nums is None:
                print(f"Anlaşılamadı; numaralar 1-{size} arasında olmalı (örnek: 2,3 hariç).")
                continue
            return nums
        return None


async def _learn_filter(llm, criteria, kind: str, phrase: str, record: dict):
    """Q31/Q35: kimligi LinkedIn'in filtre kutusundan ogren; olmazsa Q32 yedegi (konum: merkez suzmesi,
    sektor: arama kelimesi). Ogrenilen kayit criteria.new_entries'e girer, ayara ancak onayda yazilir."""
    print(f"[FILTRE] '{phrase}' {kind} kimliği ayarda yok; LinkedIn'in filtre kutusundan öğreniliyor ...")

    async def choose(suggestions: list[str]) -> list[int]:
        listing = "\n".join(f"{i}. {s}" for i, s in enumerate(suggestions, 1))
        sel, _ = await _structured(llm, SektorSecimi, SEKTOR_PROMPT,
                                   f"Komut: {record['task']}\nSektor ifadesi: {phrase}\n<oneriler>\n{listing}\n</oneriler>",
                                   record)
        return sel.secilenler if sel else []

    box = await resolve_filter(session.page, kind, phrase, choose if kind == "sektor" else None)
    record.setdefault("filtre_kutusu", []).append(box.record())
    if box.ids:
        section, key, entry = learned_entry(box)
        (use_location if kind == "konum" else use_sector)(criteria, key, entry, learned=True)
        criteria.new_entries = [e for e in criteria.new_entries if e[:2] != (section, key)] + [(section, key, entry)]
        print(f"[FILTRE] LinkedIn önerisi uygulandı: {' + '.join(box.chosen)}")
        if box.note:
            criteria.notes.append(f"Sektör önerilerinden bazıları seçilemedi ({box.note}); seçilenlerle arandı.")
        return
    why = f"LinkedIn'de '{phrase}' için {kind} filtresi bulunamadı ({box.note})"
    (location_fallback if kind == "konum" else sector_fallback)(criteria, phrase, why)
    print(f"[FILTRE] {why}; yedek yol kullanılıyor.")


async def _search(llm, criteria, settings: dict, record: dict):
    """Arama. LinkedIn KAYITLI bir konum/sektor kimligini degistirirse kayit eskimistir: silinir, kimlik filtre
    kutusuyla bir kez yeniden ogrenilir ve arama bir kez tekrarlanir. Ikinci kez olursa durur."""
    try:
        return await search_companies(session.page, criteria.keywords, criteria.filters)
    except FilterChanged as e:
        stale = [(p, criteria.sources[p]) for p in sorted(e.changed) if p in criteria.sources]
        if not stale or len(stale) != len(e.changed) or any(learned for _, (_, _, learned) in stale):
            raise   # buyukluk/kelime degisti ya da az once ogrenilen kimlik tutmadi: tahmin yok, dur
        for param, (section, key, _) in stale:
            kind = "konum" if section == "konumlar" else "sektor"
            settings.get(section, {}).pop(key, None)
            save_settings(settings)
            print(f"[AYAR] Kayıtlı {kind} '{key}' LinkedIn'de artık geçerli görünmüyor; kayıt silindi.")
            criteria.notes.append(f"Kayıtlı {kind} kimliği ('{key}') eskimişti; silindi ve yeniden öğrenildi.")
            record.setdefault("ayar_silindi", []).append([section, key])
            await _learn_filter(llm, criteria, kind, criteria.phrases.get(kind) or key, record)
        finalize_keywords(criteria)
        record["arama"].update(filtreler=criteria.filters, kelime=criteria.keywords)
        if not criteria.filters and not criteria.keywords:
            raise RuntimeError("Yenilenen filtreyle de arama ölçütü kalmadı; yer adıyla kelime araması yapılmaz.")
        return await search_companies(session.page, criteria.keywords, criteria.filters)


def _save_learned(criteria, settings: dict, record: dict):
    """Onaylanan plandaki yeni ogrenilen filtreleri ayar dosyasina yazar (Q31/Q38)."""
    if not criteria.new_entries:
        return
    for section, key, entry in criteria.new_entries:
        settings.setdefault(section, {})[key] = entry
        print(f"[AYAR] Kaydedildi: {'konum' if section == 'konumlar' else 'sektör'} '{key}' = {entry['ad']}")
    save_settings(settings)
    record["ayar_kaydedildi"] = [[s, k] for s, k, _ in criteria.new_entries]


async def _criteria_companies(llm, hedef, settings: dict, dry_run: bool, record: dict):
    """Olcute gore sirket: (ayarda olmayan konum/sektor -> filtre kutusu, Q31) -> TEK filtreli arama (ilk sayfa)
    -> kod ve model eler -> kod secer (Q11/Q27) -> tek onay (e / h / '2,4 hariç') -> yeni filtreler kaydedilir
    -> sirketler TEK TEK takip edilir; LinkedIn uyarisinda hepsi durur (Q17)."""
    criteria = build_criteria(hedef, settings)
    record["arama"] = {"filtreler": criteria.filters, "kelime": criteria.keywords, "istenen": criteria.count}
    print(f"[KESIF] Anlaşılan: {hedef.anlasilan}")
    if not criteria.filters and not criteria.keywords and not criteria.pending:
        record["status"] = "olcut yok"
        print("Komutta arama ölçütü (konum, sektör, büyüklük ya da konu) bulunamadı; hiçbir sayfa açılmadı.")
        return
    plan = Plan(anlasilan=hedef.anlasilan, islemler=hedef.islemler, mesaj=None, notlar=hedef.notlar)
    checked = check_company_plan(plan, None, dry_run)   # takip disi islemler ve gunluk sinir burada elenir
    if "follow" not in checked.steps:
        record.update(status="yapilacak islem yok", dropped=checked.dropped)
        print("Yapılacak işlem yok (sayfa açılmadı):")
        for x in checked.dropped + checked.notes:
            print(f"  - {x}")
        return

    await session.start()
    for kind in ("konum", "sektor"):
        if kind in criteria.pending:
            await _learn_filter(llm, criteria, kind, criteria.pending[kind], record)
    finalize_keywords(criteria)
    record["arama"].update(filtreler=criteria.filters, kelime=criteria.keywords)
    if not criteria.filters and not criteria.keywords:
        record["status"] = "olcut yok"
        print("Konum filtresi bulunamadı ve başka ölçüt yok. Yer adıyla kelime araması yapılmaz (aynı adlı sayfalar "
              "çıkar); hiçbir işlem yapılmadı.")
        return
    for d in criteria.lines():
        print(f"  - {d}")
    cards = await _search(llm, criteria, settings, record)
    record["arama"]["kart_sayisi"] = len(cards)
    if not cards:
        record["status"] = "sonuc yok"
        print("[SONUC YOK] Aramada şirket çıkmadı. Arama genişletilmedi.")
        return
    code_ex = code_exclusions(cards, criteria)      # alt sayfalar ve adi yalnizca arama ifadesi olanlar (Q33/Q36)
    rest = [c for c in cards if c.no not in code_ex]
    eleme = None
    if rest:
        eleme, _ = await _structured(
            llm, Eleme, ELEME_PROMPT,
            f"Olcut: {hedef.anlasilan}\n" + "\n".join(criteria.lines()) +
            f"\n<kartlar>\n{cards_for_model(rest)}\n</kartlar>", record)

    left = DAILY_LIMITS["follow_company"] - _done_today("follow_company")
    limit = MAX_COMPANIES if dry_run else max(left, 0)
    sel = select_companies(cards, criteria, eleme, limit, code_ex)
    notes = list(criteria.notes) + checked.notes
    if not dry_run and left < criteria.count:
        notes.append(f"Bugün için {max(left, 0)} şirket takibi hakkı kaldı (sınır {DAILY_LIMITS['follow_company']}).")
    if len(sel.picked) < criteria.count:
        notes.append(f"İlk sayfada ölçüte uyan {len(sel.picked)} şirket bulundu; arama genişletilmedi.")
    record.update(secilenler=[card_record(c) for c in sel.picked], elenenler=[[c.name, why] for c, why in sel.excluded],
                  atlananlar=[c.name for c in sel.skipped_following], dropped=checked.dropped)
    show = lambda picked: print(format_criteria_plan(
        hedef.anlasilan, criteria, len(cards), Selection(picked, sel.skipped_following, sel.excluded, sel.outside,
                                                         sel.filtered_out), checked.dropped, notes, dry_run))
    show(sel.picked)
    unsaved = " Yeni öğrenilen filtreler kaydedilmedi." if criteria.new_entries else ""
    if not sel.picked:
        record["status"] = "yapilacak islem yok"
        print(f"Takip edilecek şirket yok.{unsaved}".rstrip())
        return
    excluded = await _approve_list(len(sel.picked))
    if excluded is None:
        record["status"] = "reddedildi"
        print(f"Plan reddedildi; hiçbir işlem yapılmadı.{unsaved}")
        return
    _save_learned(criteria, settings, record)
    picked = [c for i, c in enumerate(sel.picked, 1) if i not in excluded]
    if excluded:
        record["haric"] = sorted(excluded)
        print(f"[ONAY] {len(picked)} şirket kaldı: " + "; ".join(c.name for c in picked))
    if not picked:
        record["status"] = "yapilacak islem yok"
        print("Hepsi hariç tutuldu; hiçbir işlem yapılmadı.")
        return

    results = []
    for i, card in enumerate(picked, 1):
        print(f"\n[ADIM {i}/{len(picked)}] {card.name} sayfasını takip et ...")
        try:
            r = await follow_company(session.page, card.url, dry_run=dry_run)
        except LinkedInUyari as e:
            _log("kesif", {"url": card.url}, f"durdu: {e}")
            results.append((card, Result("durdu", str(e))))
            print(f"[DUR] {e}\nKalan şirketler çalıştırılmadı.")
            break
        results.append((card, r))
        print(f"[{r.status.upper()}] {r.detail}")
    print("\nSONUÇ:")
    for card in picked:
        r = next((r for c, r in results if c is card), None)
        print(f"  {card.name:<40} {r.status if r else 'calistirilmadi'}")
    record["results"] = [[c.name, r.status] for c, r in results]
    record["status"] = "durdu" if any(r.status == "durdu" for _, r in results) else "tamamlandi"


async def run_free(task: str, allow_click: bool):
    load_dotenv()
    model_name = os.getenv("MODEL", "anthropic:claude-haiku-5-5")
    model = init_chat_model(model_name, max_tokens=8000)   # dusunme tokenlari da bu sinirdan harcanir
    tools = ALL_TOOLS if allow_click else READ_ONLY_TOOLS

    agent = create_agent(
        model=model,
        tools=tools,
        system_prompt=build_system_prompt(allow_click),
        middleware=[one_tool_at_a_time, browser_errors_as_text],
    )

    stats = {"tool_calls": 0, "input_tokens": 0, "output_tokens": 0}
    final_answer = ""
    status = "yarida kesildi"   # Ctrl+C gibi durumlarda bu kalir
    started = time.time()
    print(f"[GOREV] {task}")

    try:
        await session.start()
        async for update in agent.astream(
            {"messages": [{"role": "user", "content": task}]},
            config={"recursion_limit": 25},
            stream_mode="updates",
        ):
            show(update, stats)
            for data in update.values():
                for msg in (data or {}).get("messages", []):
                    if msg.type == "ai" and not msg.tool_calls and msg.text.strip():
                        final_answer = msg.text.strip()
        status = "tamamlandi"
    except GraphRecursionError:
        status = "adim limiti doldu"
        print("\n[LIMIT] Adim limiti doldu, agent gorevi bitiremeden durduruldu.")
    except Exception as e:
        status = f"hata: {type(e).__name__}: {_short(e, 200)}"
        raise
    finally:
        try:
            await session.stop()
        finally:
            save_run(model_name, task, allow_click, status, started, stats, final_answer)


def save_run(model_name, task, allow_click, status, started, stats, final_answer):
    """Ozeti basar ve calistirmayi kaydeder; basarisiz calistirmalar da kayda gecer."""
    duration = round(time.time() - started, 1)
    print(f"\n[OZET] {status} | {stats['tool_calls']} arac cagrisi | "
          f"{stats['input_tokens']} girdi + {stats['output_tokens']} cikti token | {duration} sn")

    RUNS_FILE.parent.mkdir(exist_ok=True)
    with RUNS_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"), "model": model_name, "task": task,
            "allow_click": allow_click, "status": status, "duration_s": duration, **stats, "answer": final_answer,
        }, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    args = sys.argv[1:]
    flags = {a for a in args if a.startswith("--")}
    text = " ".join(a for a in args if not a.startswith("--")).strip()
    unknown = flags - {"--serbest", "--allow-click", "--dry-run"}
    if unknown:
        sys.exit(f"Bilinmeyen secenek: {', '.join(sorted(unknown))}\n{__doc__}")
    if "--serbest" in flags:
        if "--dry-run" in flags:
            sys.exit("--dry-run sadece plan modunda gecerli.")
        asyncio.run(run_free(text or "LinkedIn ana sayfasini ac ve sayfada neler oldugunu 3 maddede ozetle.",
                             "--allow-click" in flags))
    else:
        if "--allow-click" in flags:
            sys.exit("--allow-click sadece --serbest ile gecerli; plan modunda islemleri sabit fonksiyonlar yapar.")
        if not text:
            sys.exit(__doc__)
        asyncio.run(run_plan(text, "--dry-run" in flags))
