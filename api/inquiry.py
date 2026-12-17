"""Website inquiry mail. Sends through the Porkbun mailbox. Stores nothing."""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, formatdate

log = logging.getLogger("inquiry")

DEFAULT_MAILBOX = "dubai@maxx-on.com"
DEFAULT_HOST = "smtp.porkbun.com"
DEFAULT_PORT = 587
POW_BITS = 16
MIN_AGE_SECONDS = 2
MAX_AGE_SECONDS = 20 * 60
SUBMIT_LIMIT = 8
SUBMIT_WINDOW = 15 * 60
CHALLENGE_LIMIT = 40
CHALLENGE_WINDOW = 15 * 60

# English labels are fixed so the business inbox does not change with the site language.
CATEGORIES = {
    "amplifiers": ("AMPLIFIERS", "Amplifiers"),
    "microphones": ("MICROPHONES", "Microphones"),
    "speakers": ("SPEAKERS", "Speakers"),
    "mixers": ("MIXERS", "Mixers"),
    "horns": ("HORNS", "Horns"),
    "useless": ("EXTRAS / SPARES", "Extras / Spares"),
    "pa-systems": ("PA SYSTEMS", "PA Systems"),
    "stands": ("STANDS", "Stands"),
}

_HITS: dict[tuple[str, str], list[float]] = {}
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def reset_state():
    _HITS.clear()


def valid_email(value) -> bool:
    text = str(value or "").strip()
    if not text or len(text) > 254 or any(char in text for char in "\r\n\t "):
        return False
    if ".." in text:
        return False
    return _EMAIL_RE.fullmatch(text) is not None


def valid_phone(value) -> bool:
    text = str(value or "").strip()
    if not text or len(text) > 32:
        return False
    if text.count("+") > 1 or ("+" in text and not text.startswith("+")):
        return False
    if text.count("(") != text.count(")"):
        return False
    if not re.fullmatch(r"[+\d(][\d\s().-]{6,31}", text):
        return False
    digits = re.sub(r"\D", "", text)
    if not 8 <= len(digits) <= 15:
        return False
    if len(set(digits)) == 1:
        return False
    return True


def _secret() -> bytes:
    return (os.environ.get("INQUIRY_SIGNING_SECRET") or os.environ.get("SMTP_PASSWORD") or "").encode()


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()


def _allow(bucket: str, ip: str, limit: int, window: int, now: float) -> bool:
    key = (bucket, (ip or "unknown")[:64])
    hits = [stamp for stamp in _HITS.get(key, []) if now - stamp < window]
    if len(hits) >= limit:
        _HITS[key] = hits
        return False
    hits.append(now)
    _HITS[key] = hits
    if len(_HITS) > 5000:
        _HITS.clear()
        _HITS[key] = [now]
    return True


def _pow_valid(nonce: str, counter, difficulty: int) -> bool:
    if isinstance(counter, bool) or not isinstance(counter, int):
        return False
    if counter < 0 or counter > 5_000_000:
        return False
    if not isinstance(difficulty, int) or difficulty != POW_BITS:
        return False
    digest = hashlib.sha256(f"{nonce}:{counter}".encode()).digest()
    full, rem = divmod(difficulty, 8)
    if digest[:full] != b"\x00" * full:
        return False
    if rem and digest[full] >> (8 - rem):
        return False
    return True


def _challenge_ok(body: dict, now: float) -> bool:
    nonce = str(body.get("nonce") or "")
    token = str(body.get("token") or "")
    try:
        iat = int(body.get("iat"))
        exp = int(body.get("exp"))
        difficulty = int(body.get("difficulty"))
    except (TypeError, ValueError):
        return False
    if not nonce or len(nonce) > 80 or "|" in nonce or len(token) != 64:
        return False
    payload = f"{nonce}|{iat}|{exp}|{difficulty}"
    if not hmac.compare_digest(_sign(payload), token):
        return False
    if difficulty != POW_BITS:
        return False
    if now < iat + MIN_AGE_SECONDS or now > exp or exp - iat != MAX_AGE_SECONDS:
        return False
    return _pow_valid(nonce, body.get("counter"), difficulty)


def issue_challenge(ip: str, now: float | None = None):
    current = time.time() if now is None else now
    if not _secret():
        return 503, {"ok": False}
    if not _allow("challenge", ip, CHALLENGE_LIMIT, CHALLENGE_WINDOW, current):
        return 429, {"ok": False}
    iat = int(current)
    exp = iat + MAX_AGE_SECONDS
    nonce = secrets.token_urlsafe(18)
    payload = f"{nonce}|{iat}|{exp}|{POW_BITS}"
    return 200, {
        "nonce": nonce,
        "iat": iat,
        "exp": exp,
        "difficulty": POW_BITS,
        "token": _sign(payload),
    }


def _clean_question(value) -> str:
    text = str(value or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text or len(text) > 4000:
        raise ValueError("question")
    if len(re.findall(r"https?://", text, flags=re.I)) > 3:
        raise ValueError("question")
    return text


def build_inquiry(body: dict, submitted_at: str):
    category = str(body.get("category") or "").strip()
    if category and category not in CATEGORIES:
        raise ValueError("category")
    question = _clean_question(body.get("question"))
    email = str(body.get("email") or "").strip()
    phone = str(body.get("phone") or "").strip()
    if not valid_email(email) or not valid_phone(phone):
        raise ValueError("contact")
    subject_label, body_label = CATEGORIES.get(category, ("GENERAL", "Any category"))
    if not category:
        subject_label, body_label = "GENERAL", "Any category"
    subject = f"[MAXX-ON WEBSITE INQUIRY] {subject_label} | NEW INQUIRY"
    text = "\n".join(
        [
            f"Category: {body_label}",
            "Question:",
            question,
            "",
            f"Email: {email}",
            f"Phone: {phone}",
            f"Submitted: {submitted_at}",
        ]
    )
    return {
        "subject": subject,
        "text": text,
        "reply_to": email,
        "category": category,
    }


def mailbox_settings():
    user = (os.environ.get("SMTP_USER") or DEFAULT_MAILBOX).strip()
    password = os.environ.get("SMTP_PASSWORD") or ""
    sender = (os.environ.get("INQUIRY_FROM") or user).strip()
    recipient = (os.environ.get("INQUIRY_TO") or DEFAULT_MAILBOX).strip()
    host = (os.environ.get("SMTP_HOST") or DEFAULT_HOST).strip()
    try:
        port = int(os.environ.get("SMTP_PORT") or DEFAULT_PORT)
    except ValueError:
        port = DEFAULT_PORT
    starttls = (os.environ.get("SMTP_STARTTLS") or "true").strip().lower() not in {"0", "false", "no", "off"}
    return {
        "user": user,
        "password": password,
        "sender": sender,
        "recipient": recipient,
        "host": host,
        "port": port,
        "starttls": starttls,
    }


def make_message(inquiry: dict, settings: dict) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr(("MAXX-ON Website", settings["sender"]))
    message["To"] = settings["recipient"]
    message["Reply-To"] = inquiry["reply_to"]
    message["Subject"] = inquiry["subject"]
    message["Date"] = formatdate(localtime=False)
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(inquiry["text"])
    return message


def send_smtp(message: EmailMessage, settings: dict | None = None):
    settings = settings or mailbox_settings()
    if not settings["password"] or not valid_email(settings["sender"]) or not valid_email(settings["recipient"]):
        raise RuntimeError("smtp is not configured")
    if settings["port"] == 465:
        smtp = smtplib.SMTP_SSL(settings["host"], settings["port"], timeout=20, context=ssl.create_default_context())
    else:
        smtp = smtplib.SMTP(settings["host"], settings["port"], timeout=20)
    try:
        smtp.ehlo()
        if settings["port"] != 465 and settings["starttls"]:
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
        smtp.login(settings["user"], settings["password"])
        smtp.send_message(message)
    finally:
        try:
            smtp.quit()
        except Exception:
            smtp.close()


def submit_inquiry(body, ip: str, now: float | None = None, deliver=None):
    current = time.time() if now is None else now
    if not isinstance(body, dict):
        return 400, {"ok": False}
    if not _allow("submit", ip, SUBMIT_LIMIT, SUBMIT_WINDOW, current):
        return 429, {"ok": False}
    honeypot = str(body.get("company_url") or "").strip()
    if honeypot:
        return 200, {"ok": True}
    if not _secret() or not _challenge_ok(body, current):
        return 400, {"ok": False}
    stamp = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(current))
    try:
        inquiry = build_inquiry(body, stamp)
    except ValueError:
        return 400, {"ok": False}
    settings = mailbox_settings()
    message = make_message(inquiry, settings)
    try:
        if deliver:
            deliver(message)
        else:
            send_smtp(message, settings)
    except Exception:
        log.exception("inquiry send failed")
        return 502, {"ok": False}
    return 200, {"ok": True}
