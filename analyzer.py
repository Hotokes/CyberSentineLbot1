"""Аналізатор повідомлень: текст + посилання -> рівень ризику."""
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import joblib

MODEL_PATH = Path(__file__).parent / "model.joblib"

# ---------- 1. Пошук посилань ----------
URL_RE = re.compile(
    r"(?i)(?:https?://|www\.)[^\s<>\"']+"
    r"|\b(?:bit\.ly|tinyurl\.com|cutt\.ly|is\.gd|goo\.gl|rebrand\.ly|ow\.ly|tiny\.cc|shorturl\.at)/[^\s<>\"']+"
    r"|\b(?:[a-z0-9-]+\.)+(?:com|net|org|xyz|top|click|online|site|icu|vip|buzz|"
    r"link|cc|tk|ml|ga|cf|gq|ua|me|ru|info|biz|live|shop)\b(?:/[^\s<>\"']*)?"
)

# Офіційні домени (якщо адреса належить їм — вважаємо безпечною)
OFFICIAL = {
    "privatbank.ua", "monobank.ua", "oschadbank.ua", "raiffeisen.ua",
    "novaposhta.ua", "ukrposhta.ua", "olx.ua", "diia.gov.ua", "gov.ua",
    "paypal.com", "apple.com", "google.com", "facebook.com",
    "instagram.com", "telegram.org", "t.me", "wikipedia.org", "youtube.com",
}
BRANDS = [
    "privat", "mono", "oschad", "raiffeisen", "novaposhta", "nova-poshta",
    "ukrposhta", "olx", "diia", "paypal", "apple", "google", "facebook",
    "instagram", "telegram", "kyivstar", "vodafone", "lifecell",
]
SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "cutt.ly", "is.gd", "goo.gl",
              "rebrand.ly", "ow.ly", "tiny.cc", "shorturl.at"}
BAD_TLDS = {"xyz", "top", "click", "online", "site", "icu", "tk", "ml", "ga",
            "cf", "gq", "vip", "buzz", "cc", "link"}
BAIT_WORDS = ["login", "verify", "secure", "update", "confirm", "account",
              "pay", "unlock", "claim", "bonus", "gift", "auth", "renew"]


def extract_urls(text: str) -> list[str]:
    """Повертає список унікальних посилань з тексту."""
    found = []
    for m in URL_RE.findall(text):
        m = m.rstrip(".,!?)»\"'")
        if m and m not in found:
            found.append(m)
    return found


def url_risk(url: str) -> tuple[float, list[str]]:
    """Оцінює посилання за ознаками. Повертає (ризик 0..1, причини)."""
    has_scheme = bool(re.match(r"(?i)https?://", url))
    parsed = urlparse(url if has_scheme else "http://" + url)
    host = (parsed.hostname or "").lower()
    if not host:
        return 0.5, ["Не вдалося розібрати адресу"]

    # URL authority може містити userinfo (напр. trusted.example@evil.test).
    # urlparse.hostname повертає саме хост після @, тож перевірка безпечна.
    # Перевіряємо точний хост або його піддомен.
    if any(host == d or host.endswith("." + d) for d in OFFICIAL):
        return 0.0, []

    score, why = 0.0, []

    def add(points: float, reason: str):
        nonlocal score
        score += points
        why.append(reason)

    if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host):
        add(0.5, "Замість домену використано IP-адресу")
    if "@" in parsed.netloc:
        add(0.4, "У адресі є символ @ (приховує справжній сайт)")
    if "xn--" in host:
        add(0.4, "Домен із punycode (можлива підміна літер)")
    if host in SHORTENERS:
        add(0.35, "Скорочене посилання приховує справжню адресу")
    if host.rsplit(".", 1)[-1] in BAD_TLDS:
        add(0.3, "Підозріла доменна зона")
    if has_scheme and url.lower().startswith("http://"):
        add(0.15, "Немає шифрування (HTTP замість HTTPS)")
    if any(b in host for b in BRANDS):
        add(0.5, "Назва схожа на відомий бренд, але домен неофіційний")
    if host.count(".") >= 3:
        add(0.2, "Забагато піддоменів")
    if host.count("-") >= 2:
        add(0.15, "Багато дефісів у домені")
    if len(url) > 75:
        add(0.1, "Дуже довга адреса")
    if any(w in (host + parsed.path).lower() for w in BAIT_WORDS):
        add(0.2, "В адресі є слова-приманки (login, verify, pay тощо)")

    return min(score, 1.0), why


# ---------- 2. Аналіз тексту ----------
TEXT_RULES = [
    (r"cvv|cvc|\bpin\b|пін-?код|код (з|із) (sms|смс)|одноразов\w+ код|код, який прийде",
     0.5, "Просять конфіденційні дані (PIN, CVV або код із SMS)"),
    (r"терміново|негайно|протягом \d+ (годин|хвилин)|остання можливість|востаннє",
     0.25, "Тиск терміновістю"),
    (r"заблок\w+|призупин\w+|обмежен\w+ (картк|рахун|доступ)",
     0.25, "Лякають блокуванням картки чи акаунта"),
    (r"виграш|виграли|переможц\w+|приз\b|подарунок|безкоштовн\w+",
     0.25, "Обіцяють приз, подарунок чи безкоштовні гроші"),
    (r"інвест\w+|заробіт\w+|пасивн\w+ дохід|криптовалют\w+|\d+ ?\$|\$ ?\d+",
     0.2, "Схоже на фінансову приманку"),
    (r"підтверд\w+ (дані|особу|акаунт|картку)|верифікац\w+",
     0.25, "Просять «підтвердити» дані"),
    (r"перейдіть|натисніть|за посиланням",
     0.1, "Закликають перейти за посиланням"),
]
TEXT_RULES = [(re.compile(p, re.I), w, r) for p, w, r in TEXT_RULES]


@lru_cache(maxsize=1)
def _load_model():
    """Завантажує навчену ML-модель (якщо вона є)."""
    return joblib.load(MODEL_PATH) if MODEL_PATH.exists() else None


def text_risk(text: str) -> tuple[float, list[str]]:
    """Ризик за текстом: правила (30%) + ML-модель (70%)."""
    rule, why = 0.0, []
    for pattern, weight, reason in TEXT_RULES:
        if pattern.search(text):
            rule += weight
            why.append(reason)
    rule = min(rule, 1.0)

    model = _load_model()
    if model is None:
        return rule, why
    # Не покладаємося на порядок класів у навченій моделі.
    classes = list(model.classes_)
    if 1 not in classes:
        return rule, why
    ml = float(model.predict_proba([text])[0][classes.index(1)])
    return 0.7 * ml + 0.3 * rule, why


# ---------- 3. Підсумковий результат ----------
@dataclass
class Result:
    score: float
    level: str
    reasons: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)


def level_of(score: float) -> str:
    if score < 0.35:
        return "low"
    if score < 0.65:
        return "medium"
    return "high"


def analyze(text: str) -> Result:
    t_score, reasons = text_risk(text)
    urls = extract_urls(text)

    if urls:
        url_scores = []
        for u in urls:
            s, why = url_risk(u)
            url_scores.append(s)
            reasons += [f"{u}: {r}" for r in why]
        u_score = max(url_scores)
        # Сильніший сигнал важить більше, слабший — менше
        score = 0.6 * max(t_score, u_score) + 0.4 * min(t_score, u_score)
    else:
        score = t_score

    return Result(score=round(score, 3), level=level_of(score),
                  reasons=reasons, urls=urls)
