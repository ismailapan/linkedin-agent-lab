# linkedin-agent-lab

## Klasör yapısı

| Yol | İçerik |
|---|---|
| `agent.py` | Giriş noktası: `python agent.py "..."` |
| `linkedin_agent/` | Çekirdek modüller: planlama, keşif, sabit işlemler, tarayıcı |
| `tools/` | Yardımcı betikler: oturum kaydetme, sayfa denetimi, araç testi |
| `config/` | `kesif_ayarlari.json` (keşif filtreleri), `limitler.json` (günlük ve komut başına sınırlar) |
| `docs/` | Araştırma raporu ve notları |

Komutlar proje klasöründen çalıştırılır (`.env`, `linkedin_state.json` ve `logs/` buradadır):

```
python tools/save_session.py
python agent.py "Ravelos'u takip et" --dry-run
python agent.py "Ankara'daki toptan satış şirketlerini listele"
python agent.py "İzmir'deki en büyük 3 tekstil ya da gıda şirketini listele"
python tools/inspect_pages.py --help
python -m linkedin_agent.actions view https://www.linkedin.com/in/<kisi>
```
