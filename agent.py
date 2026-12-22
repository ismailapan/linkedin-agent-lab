"""Asama 4+: Agent'i olustur, gorev ver, her adimini izle.
Kullanim:
  python agent.py "Data Scientist Konya aramasi yap, ilk 3 kisiyi listele"
  python agent.py --allow-click "..."   (tiklama aracini da acar)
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
from langchain_core.messages import ToolMessage
from langgraph.errors import GraphRecursionError
from playwright.async_api import Error as PlaywrightError

from browser_tools import ALL_TOOLS, READ_ONLY_TOOLS, session
from prompts import build_system_prompt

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


async def main(task: str, allow_click: bool):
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
    allow_click = "--allow-click" in args
    args = [a for a in args if a != "--allow-click"]
    task = " ".join(args) or "LinkedIn ana sayfasini ac ve sayfada neler oldugunu 3 maddede ozetle."
    asyncio.run(main(task, allow_click))
