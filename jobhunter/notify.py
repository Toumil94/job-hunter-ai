"""
Notifications sur ton téléphone, sans nouveau compte : par e-mail dans ta boîte Gmail.

- message(..., urgent=True) : e-mail immédiat (entretien, recruteur qui attend une réponse).
- send_now(...)             : e-mail immédiat avec pièces jointes (dossier à finir : CV + lettre).
- message(...)              : regroupé dans un seul e-mail en fin de passage (flush).
- Telegram (TELEGRAM_BOT_TOKEN) et ntfy (NTFY_TOPIC, appli gratuite sans compte) restent possibles en plus.
"""

from __future__ import annotations

import html
import re

import requests

from . import mail
from .config import env

_buffer: list[str] = []
_attachments: list[tuple[str, bytes, str]] = []

STYLE = ("font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;font-size:15px;line-height:1.5;"
         "color:#16191D;max-width:640px")


def esc(text) -> str:
    return html.escape(str(text or ""))


def _plain(text_html: str) -> str:
    text = re.sub(r'<a href="([^"]+)">([^<]*)</a>', r"\2 (\1)", text_html)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _push_extras(text_html: str) -> None:
    """Canaux facultatifs : Telegram et ntfy."""
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    if token and chat:
        try:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=20,
                          data={"chat_id": chat, "text": text_html[:3900], "parse_mode": "HTML",
                                "disable_web_page_preview": "true"})
        except requests.RequestException:
            pass
    topic = env("NTFY_TOPIC")
    if topic:
        try:
            requests.post(f"https://ntfy.sh/{topic}", data=_plain(text_html)[:3000].encode(), timeout=20,
                          headers={"Title": "Job Hunter"})
        except requests.RequestException:
            pass


def email(subject: str, text_html: str, attachments: list[tuple[str, bytes, str]] | None = None) -> bool:
    to = env("EMAIL_RECIPIENT") or env("EMAIL_SENDER")
    body = f"<div style=\"{STYLE}\">{text_html.replace(chr(10), '<br>')}</div>"
    if not (to and mail.configured()):
        print(f"[notification] {subject}\n{_plain(text_html)}")
        return False
    try:
        mail.send(to, f"[Job Hunter] {subject}", _plain(text_html), attachments, html_body=body)
        return True
    except Exception as exc:  # pragma: no cover
        print(f"Notification impossible : {exc}")
        return False


def message(text_html: str, urgent: bool = False, subject: str = "", silent: bool = False) -> None:
    _push_extras(text_html)
    if urgent:
        email(subject or _plain(text_html).split("\n")[0][:90], text_html)
    else:
        _buffer.append(text_html)


def document(name: str, data: bytes, caption_html: str = "") -> None:
    """Pièce jointe ajoutée au prochain e-mail."""
    mime = "application/pdf" if name.lower().endswith(".pdf") else "image/jpeg"
    _attachments.append((name, data, mime))
    if caption_html:
        _buffer.append(caption_html)


def photo(name: str, data: bytes, caption_html: str = "") -> None:
    document(name, data, caption_html)


def send_now(subject: str, text_html: str) -> None:
    """E-mail immédiat avec les pièces jointes en attente."""
    _push_extras(text_html)
    files = list(_attachments)
    _attachments.clear()
    email(subject, text_html, files)


def stash(store) -> None:
    """Passages de la journée : rien n'est envoyé, tout attend le point du jour du lendemain matin."""
    if _buffer:
        old = store.get_setting("backlog", "")
        store.set_setting("backlog", "\n\n".join(filter(None, [old, *_buffer]))[-20000:])
    _buffer.clear()
    _attachments.clear()


def take_backlog(store) -> str:
    text = store.get_setting("backlog", "")
    if text:
        store.set_setting("backlog", "")
    return text


def flush(subject: str = "Mises à jour") -> None:
    if not _buffer and not _attachments:
        return
    text = "\n\n".join(_buffer)
    files = list(_attachments)
    _buffer.clear()
    _attachments.clear()
    email(subject, text, files[:12])
