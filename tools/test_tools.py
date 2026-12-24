"""Asama 3: Araclari LLM OLMADAN elle test et.
Agent'a vermeden once 'ellerin' calistigindan emin oluyoruz."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # proje koku: linkedin_agent paketi

from linkedin_agent.browser_tools import session, open_url, read_page, list_clickables, search_people


async def main():
    await session.start()
    try:
        print("1) open_url ->", await open_url.ainvoke({"url": "https://www.linkedin.com/feed/"}))
        print("\n2) read_page (ilk 500 karakter) ->\n", (await read_page.ainvoke({}))[:500])
        print("\n3) list_clickables ->\n", await list_clickables.ainvoke({}))
        print("\n4) search_people (ilk 800 karakter) ->\n",
              (await search_people.ainvoke({"keywords": "Data Scientist Konya"}))[:800])
        input("\nTarayiciya bak, sonra kapatmak icin Enter'a bas...")
    finally:
        await session.stop()


if __name__ == "__main__":
    asyncio.run(main())
