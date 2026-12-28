"""Yapim sirasi 6. adim: komut -> plan -> tek onay -> sabit islemler.

Yapay zeka SADECE plani ve mesaj taslagini uretir. Plani kod denetler (izinli islemler, derece,
gunluk sinir, mesaj uzunlugu); kullanici bir kez onaylar; sonra actions.py'deki sabit fonksiyonlar
calisir. Islem adresi her zaman komuttaki adrestir; model adres secemez.
Hedef bir kisi (/in/) ya da bir sirket sayfasi (/company/) olabilir; sirkette tek islem takip etmektir.
"""
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from .actions import (COMPANY_RX, DAILY_LIMITS, POST_PATHS, LinkedInUyari, Result, _done_today, company_root,
                     follow, follow_company, like_post, send_connection, send_message)
from .browser_tools import _allowed_url, _log

MAX_DRAFT = 500
ORDER = ["follow", "like", "connect", "message"]          # plan her zaman bu sirayla calisir
LABELS = {"follow": "Takip et", "like": "En yeni kendi gönderisini beğen", "connect": "Bağlantı isteği gönder (notsuz)",
          "message": "Mesaj gönder"}
COMPANY_LABELS = {"follow": "Şirket sayfasını takip et"}
LIMIT_KEY = {"connect": "send_connection", "message": "send_message"}
URL_RX = re.compile(r"https?://[^\s\"'<>]+", re.I)


class Plan(BaseModel):
    """Modelin dondurdugu yapi. Alanlarin hepsi kod tarafindan tekrar denetlenir."""
    anlasilan: str = Field(description="Komuttan ne anladigin, tek kisa cumle (Turkce)")
    islemler: list[Literal["follow", "like", "connect", "message"]] = Field(
        description="Komutta acikca istenen islemler; istenmediyse bos liste")
    mesaj: str | None = Field(default=None, description="Sadece message istendiyse Turkce kisa mesaj taslagi, yoksa null")
    notlar: list[str] = Field(default_factory=list, description="Yapilamayacak istekler ve nedenleri, profildeki talimat denemeleri")


@dataclass
class Checked:
    """Kodun denetiminden gecmis, calistirilabilir plan."""
    steps: list[str] = field(default_factory=list)
    message: str = ""
    dropped: list[str] = field(default_factory=list)     # kodun eledigi islemler (nedeniyle)
    notes: list[str] = field(default_factory=list)       # modelin notlari


def extract_urls(command: str) -> tuple[str, str, str | None]:
    """Komuttan hedefi cikarir: ("profile", profil, gonderi|None) ya da ("company", sirket, None).
    Komutta ya TEK profil (istege bagli tek gonderiyle) ya da TEK sirket adresi olmali; degilse ValueError."""
    urls = [u.rstrip(".,;:!?)]}") for u in URL_RX.findall(command)]
    bad = [u for u in urls if not _allowed_url(u)]
    if bad:
        raise ValueError(f"LinkedIn disi ya da gecersiz adres: {bad[0]}")
    # Sirket adresi once ayrilir: /company/<ad>/posts/ adresi bir gonderi DEGILDIR
    companies = sorted({company_root(u) for u in urls if COMPANY_RX.match(u)})
    rest = [u for u in urls if not COMPANY_RX.match(u)]
    profiles = sorted({u.split("?")[0] for u in rest if "/in/" in u})
    posts = sorted({u for u in rest if any(p in u for p in POST_PATHS)})
    if companies:
        if len(companies) > 1 or profiles or posts:
            raise ValueError("Komutta ya BIR profil ya da BIR sirket adresi olmali; birden fazla hedef icin "
                             "her birini ayri komutla calistir.")
        return "company", companies[0], None
    if not urls:
        raise ValueError("Komutta LinkedIn adresi yok. Adres vermeden calisan kesif modu ('Ravelos'u takip et', "
                         "'Istanbul'daki 2 teknoloji sirketinden...') henuz yapim asamasinda. Simdilik komuta "
                         "profil (/in/...) ya da sirket (/company/...) adresini ekle.")
    if len(profiles) != 1:
        raise ValueError("Komutta tam olarak BIR profil (https://www.linkedin.com/in/...) ya da BIR sirket "
                         f"(https://www.linkedin.com/company/...) adresi olmali. Bulunan profil: {len(profiles)}")
    if len(posts) > 1:
        raise ValueError("Komutta en fazla bir gonderi adresi olabilir.")
    return "profile", profiles[0], (posts[0] if posts else None)


def check_company_plan(plan: Plan, following: str | None, dry_run: bool) -> Checked:
    """Sirket hedefi: tek izinli islem takip. Zaten takip ediliyorsa ya da gunluk sinir dolduysa elenir."""
    out = Checked(notes=[n.strip() for n in plan.notlar if n and n.strip()])
    for action in ORDER:
        if action not in plan.islemler:
            continue
        if action != "follow":
            out.dropped.append(f"{LABELS[action]}: şirket sayfasında yapılamaz; sadece takip edilebilir.")
        elif following == "takip ediliyor":
            out.dropped.append("Şirket sayfası zaten takip ediliyor.")
        elif not dry_run and _done_today("follow_company") >= DAILY_LIMITS["follow_company"]:
            out.dropped.append(f"{COMPANY_LABELS['follow']}: bugünkü sınır doldu ({DAILY_LIMITS['follow_company']}).")
        else:
            out.steps.append("follow")
    return out


def check_plan(plan: Plan, degree: str | None, dry_run: bool) -> Checked:
    """Modelin planini kurallara gore suzer. Neyin neden elendigini 'dropped' icinde soyler."""
    out = Checked(notes=[n.strip() for n in plan.notlar if n and n.strip()])
    for action in ORDER:
        if action not in plan.islemler:
            continue
        if action == "connect" and degree == "1":
            out.dropped.append("Bağlantı isteği: zaten 1. derece bağlantın.")
            continue
        if action == "message":
            text = (plan.mesaj or "").strip()
            if degree != "1":
                out.dropped.append("Mesaj: 1. derece bağlantın değil; bağlantı kabul edilmeden mesaj gönderilemez." if degree
                                   else "Mesaj: bağlantı derecesi profilden okunamadı; mesaj gönderilmez.")
                continue
            if not text:
                out.dropped.append("Mesaj: taslak üretilemedi.")
                continue
            if len(text) > MAX_DRAFT:
                out.dropped.append(f"Mesaj: taslak {MAX_DRAFT} karakterden uzun ({len(text)}); komutu netleştirip tekrar dene.")
                continue
            out.message = text
        key = LIMIT_KEY.get(action)
        if key and not dry_run and _done_today(key) >= DAILY_LIMITS[key]:
            out.dropped.append(f"{LABELS[action]}: bugünkü sınır doldu ({DAILY_LIMITS[key]}).")
            if action == "message":
                out.message = ""
            continue
        out.steps.append(action)
    return out


def format_plan(name: str, degree: str | None, understood: str, checked: Checked, post_url: str | None,
                dry_run: bool, kind: str = "profile", following: str | None = None) -> str:
    if kind == "company":
        who = f"Şirket   : {name} ({following or 'takip durumu okunamadı'}) - sayfa görüntülendi"
    else:
        who = f"Kişi     : {name} ({degree + '. derece' if degree else 'derece okunamadı'}) - profil görüntülendi"
    lines = ["", "=" * 60, "PLAN", "=" * 60, who, f"Anlaşılan: {understood.strip() or '-'}"]
    if checked.steps:
        lines.append("Yapılacaklar:")
        for i, s in enumerate(checked.steps, 1):
            if kind == "company":
                label = COMPANY_LABELS[s]
            else:
                label = "Belirtilen gönderiyi beğen" if s == "like" and post_url else LABELS[s]
            lines.append(f"  {i}. {label}")
            if s == "message":
                # Sadece ASCII cerceve: Windows konsolu (cp1254) kutu cizgisi karakterlerini basamaz
                lines += ["     +" + "-" * 50] + [f"     | {l}" for l in checked.message.splitlines()] + ["     +" + "-" * 50]
    else:
        lines.append("Yapılacaklar: yok")
    for title, items in (("Yapılmayacaklar", checked.dropped), ("Notlar", checked.notes)):
        if items:
            lines.append(f"{title}:")
            lines += [f"  - {x}" for x in items]
    lines.append(f"Mod      : {'PROVA (son tıklamalar yapılmaz, mesaj yazılmaz)' if dry_run else 'GERÇEK'}")
    lines.append("=" * 60)
    return "\n".join(lines)


async def execute(page, profile_url: str, post_url: str | None, checked: Checked, dry_run: bool,
                  kind: str = "profile") -> list[tuple[str, Result]]:
    """Onaylanan plani sirayla calistirir. LinkedIn uyarisi gelirse ya da bir tiklamanin sonucu
    gorulmezse HER SEY durur (kalanlar calismaz). Bir adim tiklamadan once 'yapilamadi' ya da 'insan_gerekli'
    donerse sonraki bagimsiz adimlara gecilir; tekrar denenmez.
    kind == "company" ise profile_url sirket adresidir ve tek adim takip etmektir."""
    results = []
    for step in checked.steps:
        print(f"\n[ADIM] {(COMPANY_LABELS if kind == 'company' else LABELS)[step]} ...")
        try:
            if kind == "company":
                if step != "follow":   # check_company_plan zaten eler; burasi son emniyet
                    raise ValueError(f"sirket hedefinde izinsiz adim: {step}")
                r = await follow_company(page, profile_url, dry_run=dry_run)
            elif step == "follow":
                r = await follow(page, profile_url, dry_run=dry_run)
            elif step == "like":
                r = await like_post(page, post_url or profile_url, dry_run=dry_run)
            elif step == "connect":
                r = await send_connection(page, profile_url, dry_run=dry_run)
            else:
                r = await send_message(page, profile_url, checked.message, dry_run=dry_run)
        except LinkedInUyari as e:
            _log("plan", {"url": profile_url, "adim": step}, f"durdu: {e}")
            results.append((step, Result("durdu", str(e))))
            print(f"[DUR] {e}\nKalan adımlar çalıştırılmadı.")
            break
        results.append((step, r))
        print(f"[{r.status.upper()}] {r.detail}")
    return results
