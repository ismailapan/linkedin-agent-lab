"""Agent giris noktasi.

Plan modu (varsayilan, 6. adim): komuttaki TEK profil icin yapay zeka bir plan ve gerekiyorsa mesaj
taslagi cikarir; plani kod denetler, sen bir kez onaylarsin, sonra sabit islemler (actions.py) calisir.
  python agent.py "https://www.linkedin.com/in/<kisi> takip et ve son gonderisini begen"
  python agent.py "https://www.linkedin.com/in/<kisi> baglanti istegi at" --dry-run
  python agent.py "https://www.linkedin.com/in/<kisi> gecen haftaki etkinlik icin tesekkur mesaji gonder"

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

from actions import LinkedInUyari, view_profile
from browser_tools import ALL_TOOLS, READ_ONLY_TOOLS, session
from planner import MAX_DRAFT, Plan, check_plan, execute, extract_urls, format_plan
from prompts import PLANNER_PROMPT, build_system_prompt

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
    """Profili oku -> plan -> kod denetimi -> tek onay -> uygula. Her calistirma logs/runs.jsonl'e yazilir."""
    load_dotenv()
    try:
        profile_url, post_url = extract_urls(command)
    except ValueError as e:
        print(f"[HATA] {e}")
        sys.exit(1)
    model_name = os.getenv("MODEL", "anthropic:claude-haiku-5-5")
    planner = init_chat_model(model_name, max_tokens=8000).with_structured_output(
        Plan, method="json_schema", include_raw=True)

    started = time.time()
    record = {"mode": "plan", "model": model_name, "task": command, "dry_run": dry_run, "status": "yarida kesildi",
              "input_tokens": 0, "output_tokens": 0}
    print(f"[KOMUT] {command}")
    try:
        await session.start()
        view = await view_profile(session.page, profile_url)
        if view.status != "yapildi":
            record["status"] = f"profil acilamadi: {view.detail}"
            print(f"[YAPILAMADI] {view.detail}")
            return
        name, degree = view.data["name"], view.data["degree"]
        print(f"[PROFIL] {name} ({degree or '?'}. derece) okundu, plan hazirlaniyor...")

        out = await planner.ainvoke([
            SystemMessage(PLANNER_PROMPT),
            HumanMessage(f"Komut: {command}\n\nKisi: {name}\nBaglanti derecesi: {degree or 'okunamadi'}\n"
                         f"<profil>\n{view.data['text']}\n</profil>"),
        ])
        usage = getattr(out.get("raw"), "usage_metadata", None) or {}
        record["input_tokens"], record["output_tokens"] = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        plan = out.get("parsed")
        if plan is None:
            record["status"] = f"plan uretilemedi: {_short(out.get('parsing_error'), 200)}"
            print(f"[HATA] Plan uretilemedi: {_short(out.get('parsing_error'), 200)}")
            return

        checked = check_plan(plan, degree, dry_run)
        record.update(plan=checked.steps, message_len=len(checked.message), dropped=checked.dropped)
        show = lambda: print(format_plan(name, degree, plan.anlasilan, checked, post_url, dry_run))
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

        results = await execute(session.page, profile_url, post_url, checked, dry_run)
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
            record["duration_s"] = round(time.time() - started, 1)
            print(f"\n[OZET] {record['status']} | {record['input_tokens']} girdi + {record['output_tokens']} cikti token"
                  f" | {record['duration_s']} sn")
            RUNS_FILE.parent.mkdir(exist_ok=True)
            with RUNS_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), **record}, ensure_ascii=False) + "\n")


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
