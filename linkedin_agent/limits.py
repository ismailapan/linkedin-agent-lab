"""Islem sinirlari: config/limitler.json'dan okunur. Dosya yoksa ya da bozuksa hicbir islem baslamaz (sessizce
varsayilana donulmez)."""
import json
from pathlib import Path

LIMITS_FILE = Path(__file__).resolve().parent.parent / "config" / "limitler.json"
DAILY_KEYS = {"baglanti_istegi": "send_connection", "mesaj": "send_message", "sirket_takibi": "follow_company"}
MAX_PER_COMMAND_CAP = 10        # aramada yalnizca ilk sayfa okunur: en fazla 10 kart


def load_limits(path: Path = LIMITS_FILE) -> tuple[dict[str, int], int]:
    """Doner: ({fonksiyon adi: gunluk sinir}, komut basina sinir). Hatali dosyada ValueError."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"config/limitler.json okunamadi: {e}") from None

    def number(value, name: str, low: int, high: int | None = None) -> int:
        if type(value) is not int or value < low or (high is not None and value > high):
            wanted = f"{low}-{high} arasinda" if high is not None else f"{low} ya da daha buyuk"
            raise ValueError(f"config/limitler.json: '{name}' {wanted} bir tam sayi olmali (yazan: {value!r}).")
        return value

    daily = data.get("gunluk") if isinstance(data, dict) else None
    if not isinstance(daily, dict):
        raise ValueError("config/limitler.json: 'gunluk' bolumu yok.")
    return ({action: number(daily.get(key), key, 0) for key, action in DAILY_KEYS.items()},
            number(data.get("komut_basina"), "komut_basina", 1, MAX_PER_COMMAND_CAP))


DAILY_LIMITS, MAX_PER_COMMAND = load_limits()
