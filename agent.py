"""Agent giris noktasi.

Plan modu (varsayilan, 6. adim): komuttaki TEK profil icin yapay zeka bir plan ve gerekiyorsa mesaj
taslagi cikarir; plani kod denetler, sen bir kez onaylarsin, sonra sabit islemler (actions.py) calisir.
  python agent.py "https://www.linkedin.com/in/<kisi> takip et ve son gonderisini begen"
  python agent.py "https://www.linkedin.com/in/<kisi> baglanti istegi at" --dry-run
  python agent.py "https://www.linkedin.com/in/<kisi> gecen haftaki etkinlik icin tesekkur mesaji gonder"
  python agent.py "https://www.linkedin.com/company/<sirket>/ sayfasini takip et" [--dry-run]

Kesif modu (komutta adres yoksa; su an sadece adi verilen TEK sirketi takip etme):
  python agent.py "Ravelos'u takip et" [--dry-run]
  -> model sirket adini cikarir, kod tek bir sirket aramasi yapar, karti secer, sen onaylarsin.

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

from actions import LinkedInUyari, view_company, view_profile
from browser_tools import ALL_TOOLS, READ_ONLY_TOOLS, session
from discovery import (Hedef, Secim, card_record, cards_for_model, decide, format_discovery, match_by_name,
                       search_companies)
from planner import (MAX_DRAFT, URL_RX, Plan, check_company_plan, check_plan, execute, extract_urls,
                     format_plan)
from prompts import KESIF_PROMPT, PLANNER_PROMPT, SECIM_PROMPT, build_system_prompt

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
    """Kesif modu, ilk dilim: adi verilen TEK sirketi takip etme.
    Model komuttan hedefi cikarir -> kod TEK bir sirket aramasi yapar (ilk sayfa) -> ad birebir eslesirse kod,
    eslesmezse model kart secer -> kod denetler -> tek onay -> follow_company."""
    load_dotenv()
    model_name = os.getenv("MODEL", "anthropic:claude-haiku-5-5")
    llm = init_chat_model(model_name, max_tokens=4000)
    started = time.time()
    record = {"mode": "kesif", "model": model_name, "task": command, "dry_run": dry_run,
              "status": "yarida kesildi", "input_tokens": 0, "output_tokens": 0}
    print(f"[KOMUT] {command}")
    try:
        hedef, err = await _structured(llm, Hedef, KESIF_PROMPT, f"Komut: {command}", record)
        if hedef is None:
            record["status"] = f"hedef cikarilamadi: {_short(err, 200)}"
            print(f"[HATA] Komut anlasilamadi: {_short(err, 200)}")
            return
        name = " ".join((hedef.sirket_adi or "").split())
        record["hedef"] = {"tur": hedef.tur, "sirket_adi": name, "islemler": hedef.islemler}
        if hedef.tur != "adi_verilen_sirket" or not name or len(name) > 80 or URL_RX.search(name):
            record["status"] = "desteklenmeyen kesif"
            print(f"[KESIF] Anlaşılan: {hedef.anlasilan}")
            print("Bu tür komut henüz desteklenmiyor. Adres vermeden şu an yalnızca adı verilen TEK bir "
                  "şirketi takip etme çalışıyor (örnek: \"Ravelos'u takip et\"). Hiçbir sayfa açılmadı.")
            for n in hedef.notlar:
                print(f"  - {n}")
            return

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
    except LinkedInUyari as e:
        record["status"] = f"durdu: {_short(e, 200)}"
        print(f"[DUR] {e}")
    except RuntimeError as e:   # arama sayfasi acilamadi vb.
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
