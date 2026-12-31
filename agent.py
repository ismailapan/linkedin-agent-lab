"""Agent giris noktasi.

Plan modu (varsayilan, 6. adim): komuttaki TEK profil icin yapay zeka bir plan ve gerekiyorsa mesaj
taslagi cikarir; plani kod denetler, sen bir kez onaylarsin, sonra sabit islemler (actions.py) calisir.
  python agent.py "https://www.linkedin.com/in/<kisi> takip et ve son gonderisini begen"
  python agent.py "https://www.linkedin.com/in/<kisi> baglanti istegi at" --dry-run
  python agent.py "https://www.linkedin.com/in/<kisi> gecen haftaki etkinlik icin tesekkur mesaji gonder"
  python agent.py "https://www.linkedin.com/company/<sirket>/ sayfasini takip et" [--dry-run]

Kesif modu (komutta adres yoksa):
  python agent.py "Ravelos'u takip et" [--dry-run]
  python agent.py "Istanbul'daki 2 buyuk teknoloji sirketini takip et" [--dry-run]
  -> model hedefi cikarir, kod TEK bir sirket aramasi yapar (filtreler kesif_ayarlari.json'dan),
     sirketleri secer, sen bir kez onaylarsin (e / h / "2,3 hariç").
  python agent.py "Aselsan'in CTO'suyla baglanti kur" [--dry-run]
  python agent.py "Ankara'daki 2 yazilim sirketinden birer yoneticiyle baglanti kur" [--dry-run]
  python agent.py "Ankara'daki 3 Data Scientist'i takip et" [--dry-run]
  -> kisi kesfi: sirket(ler) -> kisi aramasi (ilk sayfa) -> model rolu tasiyanlari secer, kod denetler ->
     tek onay (e / h / "2,3 hariç" / d: mesaj sablonu) -> kisi kisi islem.
  python agent.py "Netcad'den Ahmet Yilmaz'a baglanti kur ve son gonderisini begen" [--dry-run]
  python agent.py "Istanbul'daki Ayse Kaya'yi takip et" / "CTO Mehmet Demir'e baglanti kur"
  -> adi verilen kisi: sirket, sehir ya da unvan ipucu zorunlu; her ad icin tek arama, ad eslesmesini kod yapar;
     ayni adla 2-5 kisi cikarsa numarayla secersin, daha fazlasinda daha belirgin ipucu istenir.

  python agent.py "Ankara'daki toptan satis sirketlerini listele"
  python agent.py "Aselsan'in yoneticilerini goster" / "Ankara'daki 5 Data Scientist'i bul"
  -> listeleme: ayni arama ve eleme, ama plan/onay yok ve hicbir islem yapilmaz; sayi yoksa en fazla 10 sonuc.

Serbest mod (eski agent: arama, sayfa okuma; tiklama her seferinde ayri onayla):
  python agent.py --serbest "Data Scientist Konya aramasi yap, ilk 3 kisiyi listele"
  python agent.py --serbest --allow-click "..."
"""
import asyncio
import json
import os
import re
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

from linkedin_agent.actions import (DAILY_LIMITS, LinkedInUyari, Result, _done_today, follow, follow_company, like_post, send_connection,
                     send_message, view_company, view_profile)
from linkedin_agent.browser_tools import ALL_TOOLS, READ_ONLY_TOOLS, _goto, _log, session
from linkedin_agent.discovery import (MAX_COMPANIES, Eleme, FilterChanged, Hedef, HedefIstek, Secim, SektorSecimi, Selection, _card_line, build_criteria,
                       card_record, cards_for_model, code_exclusions, decide, finalize_keywords, format_company_list,
                       format_criteria_plan,
                       format_discovery, learned_entry, load_settings, location_fallback, match_by_name,
                       parse_exclusions, resolve_filter, save_settings, search_companies, sector_fallback,
                       select_companies, settings_for_prompt, settle_sectors, split_sectors, drop_company_filters, use_location, use_sector,
                       user_spelling, wants_biggest)
from linkedin_agent.people import (MAX_NAME_MATCHES, MAX_PEOPLE, KisiSecimi, MesajTaslagi, PickedPerson, clean_person_name, company_id,
                    forget_company_id, in_location, name_match, name_tokens, norm_profile, person_record, role_queries, search_people, split_roles,
                    term_in)
from linkedin_agent.people import cards_for_model as people_for_model
from linkedin_agent.people import code_exclusions as people_exclusions
from linkedin_agent.people import done_before
from linkedin_agent.planner import (LABELS, LIMIT_KEY, MAX_DRAFT, ORDER, URL_RX, Plan, check_company_plan, check_plan, execute,
                     extract_urls, format_plan)
from linkedin_agent.prompts import (ELEME_PROMPT, KESIF_PROMPT, KISI_MESAJ_PROMPT, KISI_SECIM_PROMPT, PLANNER_PROMPT, SECIM_PROMPT,
                     SEKTOR_PROMPT, build_system_prompt)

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
        hedef, err = await _structured(llm, HedefIstek, prompt, f"Komut: {command}", record)
        hedef = Hedef(**hedef.model_dump()) if hedef is not None else None
        if hedef is None:
            record["status"] = f"hedef cikarilamadi: {_short(err, 200)}"
            print(f"[HATA] Komut anlasilamadi: {_short(err, 200)}")
            return
        hedef.konum = user_spelling(command, hedef.konum)
        hedef.sektor = " | ".join(user_spelling(command, p) for p in split_sectors(hedef.sektor)) or None
        record["hedef"] = hedef.model_dump(exclude={"anlasilan", "notlar", "kisi_adlari"}, exclude_none=True)
        if hedef.kisi_adlari:
            record["hedef"]["kisi_adi_sayisi"] = len(hedef.kisi_adlari)     # adlar kayda yazilmaz
        name = " ".join((hedef.sirket_adi or "").split())
        if hedef.tur == "adi_verilen_sirket" and name and len(name) <= 80 and not URL_RX.search(name):
            await _named_company(llm, command, hedef, name, dry_run, record)
        elif hedef.tur == "olcute_gore_sirket":
            await _criteria_companies(llm, hedef, settings, dry_run, record)
        elif hedef.tur in PERSON_TYPES:
            await _people_discovery(llm, command, hedef, settings, dry_run, record)
        elif hedef.tur == "adi_verilen_kisi":
            await _named_people(llm, command, hedef, settings, dry_run, record)
        else:
            record["status"] = "desteklenmeyen kesif"
            print(f"[KESIF] Anlaşılan: {hedef.anlasilan}")
            print("Bu tür komut desteklenmiyor. Adres vermeden çalışanlar: adı verilen şirketi takip etme, ölçüte göre "
                  "şirket takibi, bir şirketin (ya da ölçüte uyan şirketlerin) belirli roldeki çalışanlarıyla işlem, "
                  "rol/unvana göre kişi bulma, adı verilen kişi (şirket, şehir ya da unvanla) ve bunların işlem yapmadan "
                  "listelenmesi. Hiçbir sayfa açılmadı.")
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


NO_ACTION = "Komutta desteklenen bir işlem ({}) ya da listeleme isteği (listele, göster, bul) yok."


def _listing(hedef) -> bool:
    """Komut yalnizca listeleme istiyor. Islem de istenmisse liste degil, onayli plan yolu calisir."""
    return hedef.sadece_liste and not hedef.islemler


MIXED_COMPANY = "Çalışanlarla işlem: şirket takibiyle aynı komutta yapılamaz; bunun için ayrı komut ver."
MIXED_PEOPLE = "Şirket sayfasını takip: kişi işlemleriyle aynı komutta yapılamaz; bunun için ayrı komut ver."


def _check_company(hedef, plan, following: str | None, dry_run: bool):
    """check_company_plan + karma komut: calisanlarla ilgili islemler tek ve acik bir satirla 'yapilmayacak' olur."""
    if not hedef.karma_komut:
        return check_company_plan(plan, following, dry_run)
    checked = check_company_plan(plan.model_copy(update={"islemler": [a for a in plan.islemler if a == "follow"]}),
                                 following, dry_run)
    checked.dropped.append(MIXED_COMPANY)
    return checked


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
    if _listing(hedef):          # model secimi gerekmez: ad ayniysa onlar, degilse aramadaki kartlar
        shown = exact or cards[:MAX_COMPANIES]
        notes = [n.strip() for n in hedef.notlar if n and n.strip()]
        if not exact:
            notes.insert(0, f"Adı tam olarak '{name}' olan sayfa yok; aramada çıkanlar gösterildi.")
        record.update(status="listelendi", liste=[card_record(c) for c in shown])
        print(format_company_list(hedef.anlasilan, [f"Arama kelimesi: {name}"], shown, [], [], notes))
        return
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
    checked = _check_company(hedef, plan, choice.card.following if choice.card else None, dry_run)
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
        checked = _check_company(hedef, plan, chosen.following, dry_run)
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
        if kind == "konum":
            use_location(criteria, key, entry, learned=True)
        else:
            use_sector(criteria, key, entry, learned=True, phrase=phrase)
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
        # Yalniz LinkedIn'in dusurdugu kimlikleri tasiyan kayitlar eskimistir ("ya da" ile birden cok sektor olabilir)
        stale = [s for p in sorted(e.changed) for s in criteria.sources.get(p, []) if set(s.ids) - e.kept(p)]
        if not stale or not e.changed <= set(criteria.sources) or any(s.learned for s in stale):
            raise   # buyukluk/kelime degisti ya da az once ogrenilen kimlik tutmadi: tahmin yok, dur
        for s in stale:
            kind = "konum" if s.section == "konumlar" else "sektor"
            settings.get(s.section, {}).pop(s.key, None)
            save_settings(settings)
            print(f"[AYAR] Kayıtlı {kind} '{s.key}' LinkedIn'de artık geçerli görünmüyor; kayıt silindi.")
            criteria.notes.append(f"Kayıtlı {kind} kimliği ('{s.key}') eskimişti; silindi ve yeniden öğrenildi.")
            record.setdefault("ayar_silindi", []).append([s.section, s.key])
            await _learn_filter(llm, criteria, kind, s.phrase, record)
        settle_sectors(criteria)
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
    -> sirketler TEK TEK takip edilir; LinkedIn uyarisinda hepsi durur (Q17).
    Listeleme: ayni arama ve eleme, sonuc gosterilir ve biter (onay, islem, filtre kaydi yok)."""
    listing, counted = _listing(hedef), bool(hedef.sayi and hedef.sayi > 0)
    if listing and not counted:
        hedef = hedef.model_copy(update={"sayi": MAX_COMPANIES})     # sayi yok: ilk sayfadaki uygunlarin hepsi
    criteria = build_criteria(hedef, settings)
    criteria.listing = listing
    record["arama"] = {"filtreler": criteria.filters, "kelime": criteria.keywords, "istenen": criteria.count}
    print(f"[KESIF] Anlaşılan: {hedef.anlasilan}")
    if not criteria.filters and not criteria.keywords and not criteria.pending:
        record["status"] = "olcut yok"
        print("Komutta arama ölçütü (konum, sektör, büyüklük ya da konu) bulunamadı; hiçbir sayfa açılmadı.")
        return
    plan = Plan(anlasilan=hedef.anlasilan, islemler=hedef.islemler, mesaj=None, notlar=hedef.notlar)
    checked = _check_company(hedef, plan, None, dry_run)   # takip disi islemler ve gunluk sinir burada elenir
    if not listing and "follow" not in checked.steps:
        record.update(status="yapilacak islem yok", dropped=checked.dropped)
        print("Yapılacak işlem yok (sayfa açılmadı):")
        for x in (checked.dropped or [NO_ACTION.format("şirketi takip")]) + checked.notes:
            print(f"  - {x}")
        return

    await session.start()
    need = criteria.count if counted or not listing else min(criteria.count, int(settings.get("varsayilan_sirket_sayisi", 3)))
    pool = await _company_pool(llm, hedef, criteria, settings, record, need, skip_following=not listing)
    if pool is None:
        return
    cards, code_ex, eleme = pool

    if listing:
        sel = select_companies(cards, criteria, eleme, MAX_COMPANIES, code_ex, skip_following=False)
        notes = list(criteria.notes) + checked.notes
        if counted and len(sel.picked) < criteria.count:
            notes.append(_few_companies(criteria, len(sel.picked)))
        record.update(status="listelendi" if sel.picked else "sonuc yok", liste=[card_record(c) for c in sel.picked],
                      elenenler=[[c.name, why] for c, why in sel.excluded])
        print(format_company_list(hedef.anlasilan, criteria.lines(), sel.picked, sel.excluded, sel.filtered_out, notes,
                                  sel.outside, criteria.location_name, criteria.search_line()))
        return

    left = DAILY_LIMITS["follow_company"] - _done_today("follow_company")
    limit = MAX_COMPANIES if dry_run else max(left, 0)
    sel = select_companies(cards, criteria, eleme, limit, code_ex)
    notes = list(criteria.notes) + checked.notes
    if not dry_run and left < criteria.count:
        notes.append(f"Bugün için {max(left, 0)} şirket takibi hakkı kaldı (sınır {DAILY_LIMITS['follow_company']}).")
    if len(sel.picked) < criteria.count:
        notes.append(_few_companies(criteria, len(sel.picked)))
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


def _few_companies(criteria, n: int) -> str:
    return (f"İlk sayfada ölçüte uyan {n} şirket bulundu; arama genişletilmedi." if criteria.searches == 1 else
            f"Bütün kademelerin ilk sayfalarında ölçüte uyan toplam {n} şirket bulundu.")


async def _company_pool(llm, hedef, criteria, settings: dict, record: dict, need: int, skip_following: bool):
    """Olcute gore sirket adaylari (oturum acik olmali): ayarda olmayan konum/sektor -> filtre kutusu (Q31) ->
    filtreli arama (ilk sayfa) -> kodun ve modelin elemesi. Komut "en büyük" diyorsa ve merkezi uyan `need` sirket
    cikmadiysa calisan siniri ayardaki kademelerle dusurulur (kademe basina bir arama, yeterli olunca durur).
    Doner (kartlar, kod elemesi, model elemesi) ya da None (record['status'] yazilir)."""
    if "konum" in criteria.pending:
        await _learn_filter(llm, criteria, "konum", criteria.pending["konum"], record)
    for phrase in list(criteria.pending.get("sektor", [])):
        await _learn_filter(llm, criteria, "sektor", phrase, record)
    settle_sectors(criteria)
    finalize_keywords(criteria)
    record["arama"].update(filtreler=dict(criteria.filters), kelime=criteria.keywords)
    if not criteria.filters and not criteria.keywords:
        record["status"] = "olcut yok"
        print("Konum filtresi bulunamadı ve başka ölçüt yok. Yer adıyla kelime araması yapılmaz (aynı adlı sayfalar "
              "çıkar); hiçbir işlem yapılmadı.")
        return None
    for d in criteria.lines():
        print(f"  - {d}")
    size = settings.get("buyukluk", {}).get("buyuk") or {}
    steps = size.get("kademeler", []) if "companySize" in criteria.filters and wants_biggest(record["task"]) else []
    cards, code_ex, eleme, bands = [], {}, Eleme(), []

    async def collect(step: dict | None):
        found = await _search(llm, criteria, settings, record)
        bands.append([step["ad"] if step else "", len(found)])
        known = {c.url for c in cards}
        new = [c for c in found if c.url not in known]
        for i, c in enumerate(new, len(cards) + 1):         # numaralar kademeler arasinda tekil kalir
            c.no, c.band, c.size = i, len(bands) - 1, step["ad"] if step else ""
        cards.extend(new)
        code = code_exclusions(new, criteria)       # alt sayfalar ve adi yalnizca arama ifadesi olanlar (Q33/Q36)
        code_ex.update(code)
        rest = [c for c in new if c.no not in code]
        if rest:
            sel, _ = await _structured(
                llm, Eleme, ELEME_PROMPT,
                f"Olcut: {hedef.anlasilan}\n" + "\n".join(criteria.lines()) +
                f"\n<kartlar>\n{cards_for_model(rest)}\n</kartlar>", record)
            asked = {c.no for c in rest}
            eleme.elenenler += [e for e in (sel.elenenler if sel else []) if e.no in asked]

    def enough() -> bool:
        sel = select_companies(cards, criteria, eleme, MAX_COMPANIES, code_ex, skip_following, count=need)
        return len(sel.picked) - len(sel.outside) >= need

    await collect(size if steps else None)
    codes = list(criteria.filters.get("companySize", []))
    for step in steps:
        if enough():
            break
        print(f"[ARAMA] {bands[-1][0]} ile yeterli şirket çıkmadı; {step['ad']} aranıyor ...")
        criteria.filters["companySize"] = list(step["kodlar"])
        criteria.described["buyukluk"] = f"Büyüklük filtresi: {step['ad']}"
        await collect(step)
        codes += step["kodlar"]
    if len(bands) > 1:
        criteria.searches = len(bands)
        criteria.filters["companySize"] = codes
        criteria.described["buyukluk"] = "Büyüklük (en büyükten başlayarak): " + " → ".join(f"{ad} ({n} kart)" for ad, n in bands)
        criteria.notes.append(f"{bands[0][0]} ile {need} uygun şirket çıkmadı; çalışan sınırı kademeli düşürüldü "
                              f"(son aranan: {bands[-1][0]}).")
        record["arama"]["kademeler"] = bands
    record["arama"].update(filtreler=dict(criteria.filters), kart_sayisi=len(cards))
    if not cards:
        record["status"] = "sonuc yok"
        print("[SONUC YOK] Aramada şirket çıkmadı. " + (f"Çalışan sınırı {bands[-1][0]} kademesine kadar düşürüldü."
                                                        if len(bands) > 1 else "Arama genişletilmedi."))
        return None
    return cards, code_ex, eleme


# ---------------------------------------------------------------- kisi kesfi

PERSON_TYPES = ("sirketten_kisi", "olcute_gore_sirketten_kisi", "olcute_gore_kisi")
PERSON_STEPS = ("follow", "like", "connect", "message")     # planner.ORDER sirasiyla calisir
MAX_SEARCHES_PER_COMPANY = 2                         # Q53
MAX_EXTRA_COMPANIES = 5                              # kisi cikmayan sirketlerin yerine en fazla bu kadar yedek sirket denenir
SHORT = {"follow": "Takip", "like": "Beğeni", "connect": "Bağlantı", "message": "Mesaj"}


async def _approve_people(size: int, has_msg: bool):
    """Kisi plani onayi: 'e' -> bos kume, '2,4 hariç' -> haric numaralar, 'd' -> mesaj sablonunu duzenle, digerleri None."""
    options = "e: evet / h: hayır / örnek: 2,3 hariç" + (" / d: mesajı düzenle" if has_msg else "")
    while True:
        answer = await asyncio.to_thread(_ask, f"Bu planı onaylıyor musun? [{options}]: ")
        if answer in ("e", "evet"):
            return set()
        if answer == "d" and has_msg:
            return "d"
        if "hari" in answer:
            nums = parse_exclusions(answer, size)
            if nums is None:
                print(f"Anlaşılamadı; numaralar 1-{size} arasında olmalı (örnek: 2,3 hariç).")
                continue
            return nums
        return None


async def _pick_named_company(llm, command: str, name: str, record: dict):
    """sirketten_kisi: adi verilen sirketin karti. Tek birebir -> kod; model emin -> model; belirsiz -> kullanici
    numarayla secer (Q29/Q30). Doner: (kart, eslesme aciklamasi) ya da (None, neden)."""
    cards = await search_companies(session.page, name)
    record["sirket_arama"] = {"kelime": name, "kart_sayisi": len(cards)}
    if not cards:
        return None, f"'{name}' için şirket bulunamadı"
    exact = match_by_name(name, cards)
    sel = None
    if len(exact) != 1:
        sel, _ = await _structured(llm, Secim, SECIM_PROMPT, f"Istenen sirket: {name}\nKomut: {command}\n<kartlar>\n"
                                   f"{cards_for_model(cards, exact)}\n</kartlar>", record)
    choice = decide(cards, exact, sel)
    if choice is None:
        return None, f"aramada '{name}' ile eşleşen şirket seçilemedi"
    if not choice.ambiguous:
        return choice.card, choice.how
    print(f"\n[ŞİRKET] {choice.how}")
    for c in choice.candidates:
        mark = "  <- model önerisi" if c.no == choice.suggested else ""
        print(f"  {_card_line(c)}{mark}\n     {c.url}")
    numbers = {c.no for c in choice.candidates}
    while True:
        answer = await asyncio.to_thread(_ask, f"Çalışanları aranacak şirketin numarası? [{', '.join(map(str, sorted(numbers)))} / h]: ")
        if answer.isdigit() and int(answer) in numbers:
            card = next(c for c in choice.candidates if c.no == int(answer))
            return card, "kullanıcı seçti"
        if answer.isdigit():
            print("Geçersiz numara.")
            continue
        return None, "şirket seçilmedi"


def _unpicked(log: dict, picked: list, company: str | None = None) -> list:
    """Modelin secmedigi kartlar (tekrarsiz; sonraki aramada secilenler haric)."""
    done = {p.card.url for p in picked}
    return [(c, co) for c, co in {c.url: (c, co) for c, co in log["unpicked"]}.values()
            if c.url not in done and company in (None, co)]


def _shortfall(per: int, picked: list, log: dict, company: str = "") -> str:
    """Istenenden az kisi bulundu: kac kart elendi, kacini model role uygun bulmadi."""
    excluded = len({c.url for c, co, _ in log["excluded"] if co == company})
    return (f"{company + ': ' if company else ''}{per} kişi istendi, {len(picked)} uygun kişi bulundu ({excluded} kişi elendi, "
            f"{len(_unpicked(log, picked, company))} kişinin unvanı role uygun bulunmadı; yalnızca ilk sayfa, arama genişletilmedi).")


def _title(card) -> str:
    """Kayit icin unvan; icinde kisinin adi gecerse {ad} yazilir."""
    return re.sub(re.escape(card.name), "{ad}", card.headline, flags=re.I)[:80] if card.name else card.headline[:80]


async def _company_people(llm, company, settings: dict, queries, per: int, geo, loc_tokens, seen: set,
                          record: dict, log: dict, place: str = ""):
    """Bir sirkette kisi bulma: kimlik (Q56) -> rol gruplari sirayla, en fazla 2 arama (Q53) -> kod eler (Q42/Q55)
    -> model secer (Q41/Q49) -> kod denetler (bu aramada gorulen, elenmemis, tekrarsiz kart).
    place dolu (konum SIRKETIN olcutu) ve kimse cikmadiysa ilk rol grubu bir kez de sehir filtresi olmadan aranir:
    sirketin yoneticisi baska sehirde yasiyor olabilir."""
    picked, judged = [], set()
    cid, cached = await company_id(session.page, company.url, settings)
    if not cid:
        log["notes"].append(f"{company.name}: şirket kimliği okunamadı; kişi araması yapılmadı.")
        return picked
    log["companies"].append([company.name, "kayıtlı" if cached else "sayfadan okundu"])
    attempts = [(q, False) for q in queries[:MAX_SEARCHES_PER_COMPANY]]
    if place and (geo or loc_tokens):
        attempts.append((queries[0], True))
    for q, relaxed in attempts:
        if relaxed:
            if picked:
                break                                        # sehirsiz deneme yalniz hic kimse cikmadiysa
            geo = loc_tokens = None
            log["excluded"] = [e for e in log["excluded"] if not (e[1] == company.name and e[2].startswith("konumu farklı"))]
            print(f"[KESIF] {company.name}: {place} konumunda uygun kişi çıkmadı; şehir filtresi olmadan aranıyor ...")
            log["notes"].append(f"{company.name}: {place} konumunda uygun kişi çıkmadı; şehir filtresi olmadan bir kez daha arandı.")
        try:
            cards = await search_people(session.page, q.query, cid, geo)
        except FilterChanged as e:
            if not cached or "currentCompany" not in e.changed:
                raise
            forget_company_id(settings, company.url)        # eskimis kimlik: bir kez sayfadan yeniden okunur
            log["notes"].append(f"{company.name}: kayıtlı şirket kimliği geçersizdi; sayfadan yeniden okundu.")
            cid, cached = await company_id(session.page, company.url, settings)
            if not cid:
                return picked
            cards = await search_people(session.page, q.query, cid, geo)
        note = "; ".join(x for x in (q.note, "şehir filtresi olmadan" if relaxed else "") if x)
        log["searches"].append([company.name, q.name, q.query, len(cards)] + ([note] if note else []))
        if relaxed:
            cards = [c for c in cards if c.url not in judged]       # ayni rol icin zaten degerlendirildi
        if not cards:
            continue
        need = per - len(picked)
        excluded = people_exclusions(cards, company.name, q.terms, loc_tokens, need_company=relaxed)
        if q is queries[0]:
            judged |= {c.url for c in cards if not excluded.get(c.no, "").startswith("konumu farklı")}
        log["excluded"] += [(c, company.name, excluded[c.no]) for c in cards if c.no in excluded]
        rest = [c for c in cards if c.no not in excluded and c.url not in seen]
        if not rest:
            continue
        sel, _ = await _structured(llm, KisiSecimi, KISI_SECIM_PROMPT,
                                   f"Sirket: {company.name}\nIstenen rol: {q.name} (arama: {q.query})\nIstenen kisi sayisi: {need}\n"
                                   f"<kartlar>\n{people_for_model(rest, q.terms)}\n</kartlar>", record)
        by_no = {c.no: c for c in rest}
        for s in (sel.secilenler if sel else []):
            c = by_no.pop(s.no, None)                       # sadece bu aramada gorulen, elenmemis kart; bir kez
            if c is None or len(picked) >= per:
                continue
            seen.add(c.url)
            picked.append(PickedPerson(c, company.name, " ".join(s.gerekce.split())[:160]))
        log["unpicked"] += [(c, company.name) for c in by_no.values()]
        if len(picked) >= per:
            break
    if not picked:
        log["notes"].append(f"{company.name}: istenen rolde kişi bulunamadı (yalnızca ilk sayfa"
                            + ("" if attempts[-1][1] else "; arama genişletilmedi") + ").")
    elif len(picked) < per and not log.get("open_ended"):
        log["notes"].append(_shortfall(per, picked, log, company.name))
    return picked


def _person_steps(picked: list, actions: list[str], dry_run: bool):
    """Kisi basina adimlar: 1. derecede baglanti yok, beklemede/onceden gonderilmis istek tekrarlanmaz, mesaj
    yalniz 1. dereceye (Q51), gunluk sinirlar plan genelinde sayilir."""
    prior = done_before(("send_connection",))
    left = {a: DAILY_LIMITS[LIMIT_KEY[a]] - _done_today(LIMIT_KEY[a]) for a in ("connect", "message")}
    for p in picked:
        c = p.card
        for a in ORDER:
            if a not in actions:
                continue
            if a == "connect":
                if c.degree == "1":
                    p.dropped.append("Bağlantı: zaten 1. derece bağlantın"); continue
                if c.pending:
                    p.dropped.append("Bağlantı: istek zaten beklemede"); continue
                if norm_profile(c.url) in prior:
                    p.dropped.append("Bağlantı: daha önce istek gönderilmiş"); continue
            if a == "message" and c.degree != "1":
                p.dropped.append("Mesaj: 1. derece bağlantın değil, mesaj atılamaz"); continue
            if a in left and not dry_run:
                if left[a] <= 0:
                    p.dropped.append(f"{LABELS[a]}: bugünkü sınır doldu ({DAILY_LIMITS[LIMIT_KEY[a]]})"); continue
                left[a] -= 1
            p.steps.append(a)


ROLE_SEARCH_LINE = "Arama    : kişi araması yalnızca ilk sayfa; şirket başına en fazla 2 arama"
NAME_SEARCH_LINE = "Arama    : her ad için tek kişi araması, yalnızca ilk sayfa; ad eşleşmesini kod denetler"


def _format_people_plan(understood: str, criteria_lines: list[str], log: dict, picked: list, template: str,
                        dropped: list[str], notes: list[str], dry_run: bool, search_line: str = ROLE_SEARCH_LINE) -> str:
    lines = ["", "=" * 60, "PLAN (kesif: kisi)", "=" * 60, f"Anlaşılan: {understood.strip() or '-'}", search_line]
    lines += [f"  - {d}" for d in criteria_lines]
    for name, how in log["companies"]:
        lines.append(f"  - Şirket: {name} (kimlik {how})")
    for s in log["searches"]:
        lines.append(f"  - {s[0] + ' | ' if s[0] else ''}{s[1]}: {s[2]} -> {s[3]} kart" + (f" ({s[4]})" if len(s) > 4 else ""))
    if picked:
        lines.append("Kişiler:")
        for i, p in enumerate(picked, 1):
            c = p.card
            lines.append(f"  {i}. {c.name} ({c.degree + '. derece' if c.degree else 'derece ?'}) | {c.headline or '-'} | {c.location or '-'}")
            if p.company:
                lines.append(f"     Şirket: {p.company}" + (f" | {c.current}" if c.current else ""))
            lines.append(f"     Neden : {p.reason or '-'}")
            lines.append("     Yapılacak: " + (", ".join(LABELS[s] for s in p.steps) or "yok"))
            if p.dropped:
                lines.append("     Yapılmayacak: " + "; ".join(p.dropped))
            lines.append(f"     {c.url}")
    else:
        lines.append("Kişiler: bulunamadı")
    if template and any("message" in p.steps for p in picked):
        lines += ["Mesaj şablonu ({ad} yerine kişinin ilk adı yazılır):", "     +" + "-" * 50]
        lines += [f"     | {l}" for l in template.splitlines()] + ["     +" + "-" * 50]
    if log.get("co_excluded"):
        lines.append("Elenen şirketler:")
        lines += [f"  - {name}: {why}" for name, why in log["co_excluded"]]
    if log["excluded"]:
        lines.append("Elenen kişiler:")
        lines += [f"  - {c.name}{' (' + co + ')' if co else ''}: {why}" for c, co, why in log["excluded"][:12]]
    for title, items in (("Yapılmayacaklar", dropped), ("Notlar", notes + log["notes"])):
        if items:
            lines.append(f"{title}:")
            lines += [f"  - {x}" for x in items]
    lines.append(f"Mod      : {'PROVA (son tıklamalar yapılmaz, mesaj yazılmaz)' if dry_run else 'GERÇEK'}")
    lines.append("=" * 60)
    return "\n".join(lines)


def _show_people_list(understood: str, criteria, companies: list, picked: list, log: dict, notes: list[str],
                      record: dict, search_line: str = ROLE_SEARCH_LINE):
    """Listeleme sonucu: ekrana yazar ve biter; onay ve islem yok. Kayda kisi adi ve profil adresi YAZILMAZ."""
    asked = done_before(("send_connection",))
    lines = ["", "=" * 60, "LİSTE (kişi)", "=" * 60, f"Anlaşılan: {understood.strip() or '-'}", search_line]
    lines += [f"  - {d}" for d in criteria.lines()]
    for s in log["searches"]:
        lines.append(f"  - {s[0] + ' | ' if s[0] else ''}{s[1]}: {s[2]} -> {s[3]} kart" + (f" ({s[4]})" if len(s) > 4 else ""))
    lines.append(f"Kişiler  : {len(picked) or 'bulunamadı'}")
    no = 0
    for co in companies or [None]:
        if co is not None:
            lines += [f"  [{co.name}] {co.industry or '-'} | merkez: {co.location or '-'} | {co.followers_text or '-'}", f"  {co.url}"]
        people = [p for p in picked if co is None or p.company == co.name]
        if co is not None and picked and not people:
            lines.append("     (uygun kişi bulunamadı)")
        for p in people:
            c, no = p.card, no + 1
            mark = "" if c.degree == "1" else "  <- istek beklemede" if c.pending else (
                "  <- daha önce istek gönderilmiş" if norm_profile(c.url) in asked else "")
            lines.append(f"  {no}. {c.name} ({c.degree + '. derece' if c.degree else 'derece ?'}) | {c.headline or '-'} | {c.location or '-'}{mark}")
            if c.current:
                lines.append(f"     Mevcut: {c.current}")
            lines.append(f"     {c.url}")
    if log.get("co_excluded"):
        lines.append("Elenen şirketler:")
        lines += [f"  - {name}: {why}" for name, why in log["co_excluded"]]
    if log["excluded"]:
        lines.append("Elenen kişiler:")
        lines += [f"  - {c.name}{' (' + co + ')' if co else ''}: {why}" for c, co, why in log["excluded"][:12]]
    if notes + log["notes"]:
        lines.append("Notlar:")
        lines += [f"  - {x}" for x in notes + log["notes"]]
    print("\n".join(lines + ["Yalnızca listelendi; hiçbir işlem yapılmadı.", "=" * 60]))
    record.update(status="listelendi" if picked else "sonuc yok",
                  liste=[{"sirket": p.company, "derece": p.card.degree, "unvan": _title(p.card)} for p in picked],
                  aramalar=log.get("record_searches") or [s[1:] for s in log["searches"]],
                  sirketler=[name for name, _ in log["companies"]],
                  elenenler=[[co, why, _title(c)] for c, co, why in log["excluded"]],
                  secilmeyenler=[[co, _title(c)] for c, co in _unpicked(log, picked)],
                  elenen_sirketler=log.get("co_excluded", []))


async def _people_discovery(llm, command: str, hedef, settings: dict, dry_run: bool, record: dict):
    """Kisi kesfi: (sirket(ler) bulunur) -> sirket kimligi -> rol aramasi -> kod eler, model secer -> kisi basina
    adimlar -> TEK onay (e / h / '2,4 hariç' / d) -> kisi kisi sabit islemler; LinkedIn uyarisinda hepsi durur."""
    print(f"[KESIF] Anlaşılan: {hedef.anlasilan}")
    dropped = [MIXED_PEOPLE] if hedef.karma_komut else []
    actions = [a for a in ORDER if a in hedef.islemler and a in PERSON_STEPS
               and not (a == "follow" and hedef.karma_komut)]          # karma komutta takip sirket icindir
    listing = _listing(hedef)
    if not actions and not listing:
        record["status"] = "yapilacak islem yok"
        print(NO_ACTION.format("takip, beğeni, bağlantı, mesaj") + " Hiçbir sayfa açılmadı.")
        for x in dropped + hedef.notlar:
            print(f"  - {x}")
        return
    role = " ya da ".join(split_roles(hedef.rol))
    if hedef.tur == "olcute_gore_kisi" and not role:
        record["status"] = "rol yok"
        print("Şirket belirtmeden kişi aramak için bir rol/unvan gerekli (örnek: \"Ankara'daki 3 Data Scientist\"). "
              "Hiçbir sayfa açılmadı.")
        return
    queries = role_queries(settings, role, hedef.rol_anahtari, hedef.rol_esanlamlilari)
    if not queries:
        record["status"] = "rol yok"
        print("Ayar dosyasında varsayılan rol grubu yok; komutta rol belirt. Hiçbir sayfa açılmadı.")
        return
    notes = [n.strip() for n in hedef.notlar if n and n.strip()]
    if not role:
        notes.append("Komutta rol yok; varsayılan roller sırayla arandı: " + " → ".join(q.name for q in queries[:MAX_SEARCHES_PER_COMPANY]) + ".")
    want = hedef.kisi_sayisi if hedef.kisi_sayisi and hedef.kisi_sayisi > 0 else None
    default = min(int(settings.get("varsayilan_kisi_sayisi", 3)), MAX_PEOPLE)
    open_ended = listing and not want                  # listede sayi yok: uygunlarin hepsi (en fazla MAX_PEOPLE)
    if open_ended and hedef.tur != "olcute_gore_sirketten_kisi":
        want = MAX_PEOPLE
    elif not want and (hedef.tur == "olcute_gore_kisi" or (hedef.tur == "sirketten_kisi" and hedef.cogul_kisi)):
        want = default
        notes.append(f"Komutta kişi sayısı yok; en fazla {default} kişi seçildi.")
    if hedef.tur == "olcute_gore_kisi":
        total = min(want, MAX_PEOPLE)
        if want and want > MAX_PEOPLE:
            notes.append(f"Komut başına en fazla {MAX_PEOPLE} kişi; {want} yerine {MAX_PEOPLE}.")
        per = total
    else:
        per = min(want or 1, MAX_PEOPLE)
        if want and want > MAX_PEOPLE:
            notes.append(f"Komut başına en fazla {MAX_PEOPLE} kişi; şirket başına {MAX_PEOPLE}.")
    criteria = build_criteria(hedef, settings)
    criteria.listing = listing
    if open_ended and hedef.tur == "olcute_gore_sirketten_kisi":
        per = max(1, MAX_PEOPLE // criteria.count)     # kisi siniri sirketlere bolunur (3 sirket -> 3'er kisi)
    if hedef.tur != "olcute_gore_sirketten_kisi":    # sirketsiz/adli sirkette yalnizca konum kullanilir
        if criteria.described.get("sektor") or criteria.pending.get("sektor") or criteria.filters.get("companySize"):
            notes.append("Sektör/büyüklük ölçütü kişi aramasında kullanılmadı.")
        drop_company_filters(criteria)
    log = {"companies": [], "searches": [], "excluded": [], "unpicked": [], "notes": [], "open_ended": open_ended}
    seen, picked = set(), []
    record["kisi_arama"] = {"tur": hedef.tur, "rol": role or None, "ifadeler": [q.query for q in queries], "kisi": per}

    await session.start()
    if hedef.tur == "olcute_gore_sirketten_kisi":
        n_companies = criteria.count
        if per * n_companies > MAX_PEOPLE:
            n_companies = max(1, MAX_PEOPLE // per)
            notes.append(f"Komut başına {MAX_PEOPLE} kişi sınırı için {criteria.count} yerine {n_companies} şirketle sınırlandı.")
        criteria.count = n_companies
        record["arama"] = {"filtreler": criteria.filters, "kelime": criteria.keywords, "istenen": criteria.count}
        if not criteria.filters and not criteria.keywords and not criteria.pending:
            record["status"] = "olcut yok"
            print("Komutta şirket ölçütü (konum, sektör, büyüklük ya da konu) bulunamadı.")
            return
        pool = await _company_pool(llm, hedef, criteria, settings, record, criteria.count, skip_following=False)
        if pool is None:
            return
        cards, code_ex, eleme = pool
        sel = select_companies(cards, criteria, eleme, MAX_COMPANIES, code_ex, skip_following=False, count=MAX_COMPANIES)
        companies = sel.picked                           # ilk criteria.count tanesi asil, sonrakiler yedek
        log["co_excluded"] = [(c.name, why) for c, why in sel.excluded]
        notes += criteria.notes
        if len(companies) < criteria.count:
            notes.append(_few_companies(criteria, len(companies)))
        if not companies:
            record["status"] = "sirket yok"
            print("[SONUC YOK] Ölçüte uyan şirket bulunamadı; kişi araması yapılmadı.")
            return
    elif hedef.tur == "sirketten_kisi":
        name = " ".join((hedef.sirket_adi or "").split())
        if not name or len(name) > 80 or URL_RX.search(name):
            record["status"] = "sirket adi yok"
            print("Komutta şirket adı anlaşılamadı; hiçbir işlem yapılmadı.")
            return
        card, how = await _pick_named_company(llm, command, name, record)
        if card is None:
            record["status"] = "sirket yok"
            print(f"[SONUC YOK] {how}; kişi araması yapılmadı.")
            return
        notes.append(f"Şirket eşleşmesi: {card.name} — {how}.")
        companies = [card]
    else:
        companies = []
    base = len(criteria.notes)
    if "konum" in criteria.pending:
        await _learn_filter(llm, criteria, "konum", criteria.pending["konum"], record)
    if hedef.tur != "olcute_gore_sirketten_kisi":
        notes += criteria.notes[base:]
    geo = (criteria.filters.get("companyHqGeo") or [None])[0]
    loc_tokens = criteria.location_tokens if (criteria.location_tokens and not geo) else None
    if geo and hedef.tur != "olcute_gore_sirketten_kisi":
        criteria.described["konum"] = f"Konum filtresi: {criteria.location_name} (kişinin konumu)"
    elif geo:
        criteria.described["kisi_konum"] = f"Kişi araması da bu konumla: {criteria.location_name}"
    elif loc_tokens:
        criteria.described["kisi_konum"] = f"Konum: {criteria.location_name} (filtre yok; kişinin konum satırı kodla süzülür)"
    if hedef.tur == "olcute_gore_sirketten_kisi":
        tried, hits = [], 0
        for company in companies[:criteria.count + MAX_EXTRA_COMPANIES]:
            if hits >= criteria.count:
                break
            if len(tried) >= criteria.count:
                print(f"[KESIF] Kişi çıkmayan şirketin yerine sıradaki deneniyor: {company.name}")
            tried.append(company)
            got = await _company_people(llm, company, settings, queries, per, geo, loc_tokens, seen, record, log,
                                        place=criteria.location_name)
            picked, hits = picked + got, hits + bool(got)
            if got and company in sel.outside:
                notes.append(f"{company.name}: merkezi {criteria.location_name} değil ({company.location or 'bilinmiyor'}).")
        if hits < criteria.count or len(tried) > criteria.count:
            notes.append(f"{criteria.count} şirket hedeflendi; {len(tried)} şirkete bakıldı, {hits} tanesinde uygun kişi bulundu.")
        companies = tried
    elif companies:
        for company in companies:
            picked += await _company_people(llm, company, settings, queries, per, geo, loc_tokens, seen, record, log)
    else:
        q = queries[0]
        cards = await search_people(session.page, q.query, None, geo)
        log["searches"].append(["", q.name, q.query, len(cards)] + ([q.note] if q.note else []))
        excluded = people_exclusions(cards, None, q.terms, loc_tokens)
        log["excluded"] += [(c, "", excluded[c.no]) for c in cards if c.no in excluded]
        rest = [c for c in cards if c.no not in excluded]
        if rest:
            sel, _ = await _structured(llm, KisiSecimi, KISI_SECIM_PROMPT,
                                       f"Istenen rol: {q.name} (arama: {q.query})\nIstenen kisi sayisi: {per}\n"
                                       f"<kartlar>\n{people_for_model(rest, q.terms)}\n</kartlar>", record)
            by_no = {c.no: c for c in rest}
            for s in (sel.secilenler if sel else []):
                c = by_no.pop(s.no, None)
                if c is not None and len(picked) < per:
                    picked.append(PickedPerson(c, "", " ".join(s.gerekce.split())[:160]))
            log["unpicked"] += [(c, "") for c in by_no.values()]
        if not picked:
            log["notes"].append("İstenen rolde kişi bulunamadı (yalnızca ilk sayfa; arama genişletilmedi).")
        elif len(picked) < per and not open_ended:
            log["notes"].append(_shortfall(per, picked, log))

    line = ROLE_SEARCH_LINE + (" (kişi çıkmazsa 1 de şehir filtresi olmadan)" if companies and geo and
                               hedef.tur == "olcute_gore_sirketten_kisi" else "")
    if listing:
        _show_people_list(hedef.anlasilan, criteria, companies, picked, log, notes, record, line)
        return
    await _plan_and_run_people(llm, command, hedef.anlasilan, criteria, settings, picked, actions, log, dropped,
                               notes, dry_run, record, line)


async def _plan_and_run_people(llm, command: str, understood: str, criteria, settings: dict, picked: list,
                               actions: list[str], log: dict, dropped: list[str], notes: list[str], dry_run: bool,
                               record: dict, search_line: str = ROLE_SEARCH_LINE):
    """Kisi listesi hazir olduktan sonrasi (kisi kesfi ve adi verilen kisi ortak): kisi basina adimlar -> mesaj
    taslagi -> plan -> TEK onay (e / h / '2,4 hariç' / d) -> kisi kisi sabit islemler; LinkedIn uyarisinda hepsi durur."""
    _person_steps(picked, actions, dry_run)
    template = ""
    if any("message" in p.steps for p in picked):
        draft, _ = await _structured(llm, MesajTaslagi, KISI_MESAJ_PROMPT, f"Komut: {command}", record)
        template = (draft.mesaj if draft else "").strip()
        problem = ("taslak üretilemedi" if not template else f"taslak {MAX_DRAFT} karakterden uzun" if len(template) > MAX_DRAFT
                   else "taslakta {ad} dışında yer tutucu var" if re.search(r"\{(?!ad\})[^}]*\}", template) else "")
        if problem:
            for p in picked:
                if "message" in p.steps:
                    p.steps.remove("message")
                    p.dropped.append(f"Mesaj: {problem}")
            template = ""
    record.update(kisiler=[person_record(p.card) | {"adimlar": p.steps, "atlanan": p.dropped} for p in picked],
                  dropped=dropped,
                  elenen_kisi=len(log["excluded"]),
                  aramalar=log.get("record_searches") or [s[1:] for s in log["searches"]],
                  sirketler=[name for name, _ in log["companies"]],
                  elenenler=[[co, why, _title(c)] for c, co, why in log["excluded"]],     # kisi adi yok, unvan var
                  secilmeyenler=[[co, _title(c)] for c, co in _unpicked(log, picked)],     # modelin secmedikleri
                  elenen_sirketler=log.get("co_excluded", []))
    show = lambda: print(_format_people_plan(understood, criteria.lines(), log, picked, template, dropped, notes, dry_run,
                                             search_line))
    show()
    unsaved = " Yeni öğrenilen filtreler kaydedilmedi." if criteria.new_entries else ""
    if not any(p.steps for p in picked):
        record["status"] = "yapilacak islem yok"
        print(f"Yapılacak işlem yok.{unsaved}")
        return
    while True:
        answer = await _approve_people(len(picked), bool(template))
        if answer != "d":
            break
        text = (await asyncio.to_thread(_ask, "Yeni mesaj şablonu ({ad} = kişinin ilk adı; alt satır için \\n): ", False))
        text = text.replace("\\n", "\n").strip()
        if not text or len(text) > MAX_DRAFT or re.search(r"\{(?!ad\})[^}]*\}", text):
            print(f"Şablon boş olamaz, {MAX_DRAFT} karakteri geçemez, {{ad}} dışında yer tutucu içeremez; değişmedi.")
            continue
        template = text
        record["mesaj_duzenlendi"] = True
        show()
    if answer is None:
        record["status"] = "reddedildi"
        print(f"Plan reddedildi; hiçbir işlem yapılmadı.{unsaved}")
        return
    _save_learned(criteria, settings, record)
    run = [p for i, p in enumerate(picked, 1) if i not in answer and p.steps]
    if answer:
        record["haric"] = sorted(answer)
    if not run:
        record["status"] = "yapilacak islem yok"
        print("Hepsi hariç tutuldu; hiçbir işlem yapılmadı.")
        return

    results, stopped = [], False
    for i, p in enumerate(run, 1):
        c, real = p.card, ""
        for step in p.steps:
            print(f"\n[ADIM {i}/{len(run)}] {c.name}: {LABELS[step]} ...")
            try:
                if step == "follow":
                    r = await follow(session.page, c.url, dry_run=dry_run)
                elif step == "connect":
                    r = await send_connection(session.page, c.url, dry_run=dry_run)
                elif step == "like":      # kisinin en yeni KENDI gonderisi; sayfadaki ad secilen kisiyle eslesmeli
                    if not real and "/in/acoa" in c.url.lower():   # kodlu adres: gercek adres profil acilinca gorunur
                        await _goto(c.url, 2000)
                        real = norm_profile(session.page.url)
                    r = await like_post(session.page, real or c.url, dry_run=dry_run, expected_name=c.name)
                elif step != "message":   # taninmayan adim asla mesaja donusmez
                    raise ValueError(f"kisi hedefinde izinsiz adim: {step}")
                else:
                    r = await send_message(session.page, c.url, template.replace("{ad}", c.name.split()[0]), dry_run=dry_run)
            except LinkedInUyari as e:
                _log("kesif", {"url": c.url, "adim": step}, f"durdu: {e}")
                results.append((p, step, Result("durdu", str(e))))
                print(f"[DUR] {e}\nKalan işlemler çalıştırılmadı.")
                stopped = True
                break
            results.append((p, step, r))
            print(f"[{r.status.upper()}] {r.detail}")
            real = norm_profile(session.page.url)
            if real and real != norm_profile(c.url):        # Q50: ACoA kodlu adres gercek adrese yonlendi
                _log("kesif_adres", {"kart": c.url, "profil": real}, "eslestirme")
        if stopped:
            break
    print("\nSONUÇ:")
    for p in run:
        for step in p.steps:
            r = next((r for q, s, r in results if q is p and s == step), None)
            print(f"  {p.card.name[:30]:<30} {SHORT[step]:<10} {r.status if r else 'calistirilmadi'}")
    record["results"] = [[p.card.url, s, r.status] for p, s, r in results]
    record["status"] = "durdu" if stopped else "tamamlandi"


# ---------------------------------------------------------------- adi verilen kisi

async def _pick_person(name: str, matches: list):
    """Ayni adla 2-5 kisi: kullanici numarayla secer ya da bu adi atlar."""
    print(f"\n[KİŞİ] '{name}' adıyla {len(matches)} kişi eşleşti:")
    for i, (c, how) in enumerate(matches, 1):
        print(f"  {i}. {c.name} ({c.degree + '. derece' if c.degree else 'derece ?'}) | {c.headline or '-'} | {c.location or '-'}")
        if c.current:
            print(f"     Mevcut: {c.current}")
        print(f"     {c.url}")
    while True:
        answer = await asyncio.to_thread(_ask, f"Hangisi? [1-{len(matches)} / h: bu adı atla]: ")
        if answer.isdigit() and 1 <= int(answer) <= len(matches):
            return matches[int(answer) - 1][0]
        if answer.isdigit():
            print("Geçersiz numara.")
            continue
        return None


async def _named_people(llm, command: str, hedef, settings: dict, dry_run: bool, record: dict):
    """Adi verilen kisi(ler). Ipucu zorunlu: sirket, sehir ya da unvan. Her ad icin TEK arama: ad + sirket kimligi;
    sirket yoksa ad + konum; yalniz unvan varsa sadece ad. Ad eslesmesini kod yapar (birebir / ek kelimeli), unvan ve
    (filtre kurulamadiysa) konum kodla suzulur. Rol aramasindaki sirket/gecmis elemeleri UYGULANMAZ: sirket filtresi
    LinkedIn'de. 0 eslesme -> bulunamadi, 1 -> plana, 2-5 -> kullanici secer, 5'ten fazla -> daha belirgin ipucu.
    Ad modele ya da kayda gitmez (komut metni haric); sonrasi kisi kesfiyle ayni plan ve tek onay."""
    print(f"[KESIF] Anlaşılan: {hedef.anlasilan}")
    dropped, notes = [], [n.strip() for n in hedef.notlar if n and n.strip()]
    actions = [a for a in ORDER if a in hedef.islemler and a in PERSON_STEPS]
    names, bad, keys = [], [], set()
    for raw in hedef.kisi_adlari:
        n = clean_person_name(raw)
        if n is None:
            bad.append(" ".join(str(raw).split())[:60])
        elif " ".join(name_tokens(n)) not in keys:
            keys.add(" ".join(name_tokens(n)))
            names.append(n)
    if bad:
        notes.append("Ad ve soyad olarak anlaşılamadı, aranmadı: " + ", ".join(bad) + ".")
    if len(names) > MAX_PEOPLE:
        notes.append(f"Komut başına en fazla {MAX_PEOPLE} kişi; ilk {MAX_PEOPLE} ad arandı.")
        names = names[:MAX_PEOPLE]
    if not names:
        record["status"] = "isim yok"
        print("Komutta kişinin adı ve soyadı anlaşılamadı (örnek: \"Netcad'den Ahmet Yılmaz'a bağlantı kur\"). "
              "Hiçbir sayfa açılmadı.")
        return
    listing = _listing(hedef)
    if not actions and not listing:
        record["status"] = "yapilacak islem yok"
        print(NO_ACTION.format("takip, beğeni, bağlantı, mesaj") + " Hiçbir sayfa açılmadı.")
        for x in dropped + notes:
            print(f"  - {x}")
        return
    company_name = " ".join((hedef.sirket_adi or "").split())
    if len(company_name) > 80 or URL_RX.search(company_name):
        company_name = ""
    role = " ya da ".join(split_roles(hedef.rol))[:80]
    criteria = build_criteria(hedef, settings)
    criteria.listing = listing
    drop_company_filters(criteria)                        # yalnizca konum kullanilir
    has_loc = bool(criteria.filters.get("companyHqGeo") or criteria.pending.get("konum"))
    if not (company_name or has_loc or role):
        record["status"] = "ipucu yok"
        print("Aynı adı taşıyan çok kişi olabilir: komuta şirket, şehir ya da unvan ekle "
              "(örnek: \"Netcad'den Ahmet Yılmaz'a bağlantı kur\"). Hiçbir sayfa açılmadı.")
        return
    terms = role_queries(settings, role, hedef.rol_anahtari, hedef.rol_esanlamlilari)[0].terms if role else []
    record["isim_arama"] = {"ad_sayisi": len(names), "sirket": bool(company_name), "konum": has_loc, "unvan": role or None}
    log = {"companies": [], "searches": [], "excluded": [], "unpicked": [], "notes": [], "record_searches": []}

    await session.start()
    cid = cached = None
    company_label, geo, loc_tokens, companies = "", None, None, []
    if company_name:
        card, how = await _pick_named_company(llm, command, company_name, record)
        if card is None:
            record["status"] = "sirket yok"
            print(f"[SONUC YOK] {how}; kişi araması yapılmadı.")
            return
        notes.append(f"Şirket eşleşmesi: {card.name} — {how}.")
        cid, cached = await company_id(session.page, card.url, settings)
        if not cid:
            record["status"] = "sirket kimligi yok"
            print(f"[YAPILAMADI] {card.name}: şirket kimliği okunamadı; kişi araması yapılmadı.")
            return
        log["companies"].append([card.name, "kayıtlı" if cached else "sayfadan okundu"])
        company_label, company_url, companies = card.name, card.url, [card]
        if has_loc:
            notes.append("Şirket verildiği için şehir aramada kullanılmadı.")
        criteria.pending.pop("konum", None)
        criteria.filters.pop("companyHqGeo", None)
        criteria.described.pop("konum", None)
    else:
        base = len(criteria.notes)
        if "konum" in criteria.pending:
            await _learn_filter(llm, criteria, "konum", criteria.pending["konum"], record)
        notes += criteria.notes[base:]
        geo = (criteria.filters.get("companyHqGeo") or [None])[0]
        loc_tokens = criteria.location_tokens if (criteria.location_tokens and not geo) else None
        if geo:
            criteria.described["konum"] = f"Konum filtresi: {criteria.location_name} (kişinin konumu)"
        elif loc_tokens:
            criteria.described["konum"] = f"Konum: {criteria.location_name} (filtre yok; kişinin konum satırı kodla süzülür)"
    if role:
        criteria.described["unvan"] = f"Unvan: {', '.join(terms)} (aramaya eklenmez; kartın unvan satırında aranır)"

    seen, picked = set(), []
    for i, name in enumerate(names, 1):
        try:
            cards = await search_people(session.page, name, cid, geo, log_keywords=f"{{ad {i}}}")
        except FilterChanged as e:
            if not cid or not cached or "currentCompany" not in e.changed:
                raise
            forget_company_id(settings, company_url)        # eskimis kimlik: bir kez sayfadan yeniden okunur
            log["notes"].append(f"{company_label}: kayıtlı şirket kimliği geçersizdi; sayfadan yeniden okundu.")
            cid, cached = await company_id(session.page, company_url, settings)
            if not cid:
                record["status"] = "sirket kimligi yok"
                print(f"[YAPILAMADI] {company_label}: şirket kimliği okunamadı.")
                return
            cards = await search_people(session.page, name, cid, geo, log_keywords=f"{{ad {i}}}")
        by_name = [(c, how) for c in cards if (how := name_match(name, c.name))]
        matches = [(c, how) for c, how in by_name if c.url not in seen
                   and (not terms or term_in(c.headline, terms) or term_in(c.current, terms))
                   and (not loc_tokens or in_location(c, loc_tokens))]
        log["searches"].append([company_label, "İsim", name, len(cards)])
        log["record_searches"].append([f"ad {i}", len(cards), len(by_name), len(matches)])   # ad kayda yazilmaz
        if not matches:
            why = (f"adla eşleşen {len(by_name)} kişiden hiçbiri unvan/konum ipucuna uymadı" if by_name
                   else "ilk sayfada adla eşleşen kişi yok")
            log["notes"].append(f"{name}: bulunamadı ({why}); arama genişletilmedi.")
            continue
        if listing:                                    # secim gerekmez: eslesenlerin hepsi gosterilir
            seen.update(c.url for c, _ in matches)
            picked += [PickedPerson(c, company_label, f"ad eşleşmesi: {how}") for c, how in matches]
            continue
        if len(matches) > MAX_NAME_MATCHES:
            log["notes"].append(f"{name}: {len(matches)} kişi eşleşti; daha belirgin bir ipucu ver (şirket, şehir ya da unvan).")
            continue
        if len(matches) == 1:
            c, how = matches[0]
            reason = f"ad eşleşmesi: {how}" + ("; unvan uyuyor" if terms else "")
        else:
            c = await _pick_person(name, matches)
            if c is None:
                log["notes"].append(f"{name}: {len(matches)} eşleşmeden seçim yapılmadı.")
                continue
            reason = f"ad eşleşmesi: {len(matches)} kişiden kullanıcı seçti"
        seen.add(c.url)
        picked.append(PickedPerson(c, company_label, reason))
    if listing:
        _show_people_list(hedef.anlasilan, criteria, companies, picked, log, notes, record, NAME_SEARCH_LINE)
        return
    await _plan_and_run_people(llm, command, hedef.anlasilan, criteria, settings, picked, actions, log, dropped,
                               notes, dry_run, record, NAME_SEARCH_LINE)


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
