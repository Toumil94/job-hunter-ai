"""
Notifications sur ton téléphone via un bot Telegram (gratuit).
Repli sur un e-mail à toi-même si Telegram n'est pas configuré.
"""

from __future__ import annotations

import html

import requests

from . import mail
from .config import env

API = "https://api.telegram.org/bot{token}/{method}"
_buffer: list[str] = []  # messages à envoyer en un seul e-mail si Telegram est absent


def _telegram(method: str, **kwargs) -> bool:
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return False
    data = {"chat_id": chat, **kwargs.pop("data", {})}
    try:
        r = requests.post(API.format(token=token, method=method), data=data, timeout=30, **kwargs)
        return r.ok
    except requests.RequestException:
        return False


def esc(text) -> str:
    return html.escape(str(text or ""))


def message(text_html: str, silent: bool = False) -> None:
    """Envoie un message (HTML Telegram : <b>, <i>, <a href>)."""
    for chunk in [text_html[i:i + 3900] for i in range(0, len(text_html), 3900)] or [""]:
        ok = _telegram("sendMessage", data={"text": chunk, "parse_mode": "HTML",
                                            "disable_web_page_preview": "true",
                                            "disable_notification": str(silent).lower()})
        if not ok:
            _buffer.append(chunk)
            return


def document(name: str, data: bytes, caption_html: str = "") -> None:
    _telegram("sendDocument", data={"caption": caption_html[:1000], "parse_mode": "HTML"},
              files={"document": (name, data)})


def photo(name: str, data: bytes, caption_html: str = "") -> None:
    _telegram("sendPhoto", data={"caption": caption_html[:1000], "parse_mode": "HTML"},
              files={"photo": (name, data)})


def flush() -> None:
    """Envoie en un seul e-mail les messages que Telegram n'a pas pu livrer."""
    if not _buffer:
        return
    text = "\n\n".join(_buffer)
    _buffer.clear()
    _email_fallback(text)


def _email_fallback(text_html: str) -> None:
    to = env("EMAIL_RECIPIENT") or env("EMAIL_SENDER")
    if not (to and mail.configured()):
        print(text_html)
        return
    import re

    plain = html.unescape(re.sub(r"<[^>]+>", "", text_html))
    try:
        mail.send(to, "[Job Hunter AI] Rapport", plain)
    except Exception as exc:  # pragma: no cover
        print(f"Notification impossible : {exc}\n{plain}")
