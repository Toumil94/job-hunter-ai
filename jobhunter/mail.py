"""
Boîte Gmail : envoi (SMTP) et lecture (IMAP) avec un mot de passe d'application.

Sert à trois choses :
- envoyer une candidature ou une relance par e-mail,
- lire les réponses des recruteurs (Relanceur),
- récupérer un code ou un lien de vérification pendant une candidature (Postulant).
"""

from __future__ import annotations

import email
import imaplib
import re
import smtplib
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr, parsedate_to_datetime
from html import unescape

from .config import env, full_name

IMAP_HOST = "imap.gmail.com"
SMTP_HOST = "smtp.gmail.com"


def configured() -> bool:
    return bool(env("EMAIL_SENDER") and env("EMAIL_APP_PASSWORD"))


@dataclass
class Mail:
    uid: str
    sender: str
    sender_domain: str
    subject: str
    date: datetime
    text: str
    message_id: str = ""


def send(to: str, subject: str, body: str, attachments: list[tuple[str, bytes, str]] | None = None,
         reply_to_msgid: str = "", html_body: str = "") -> str:
    msg = EmailMessage()
    msg["From"] = f"{full_name()} <{env('EMAIL_SENDER')}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain="gmail.com")
    if reply_to_msgid:
        msg["In-Reply-To"] = reply_to_msgid
        msg["References"] = reply_to_msgid
    msg.set_content(body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    for name, data, mime in attachments or []:
        maintype, subtype = mime.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    with smtplib.SMTP(SMTP_HOST, 587, timeout=60) as smtp:
        smtp.starttls()
        smtp.login(env("EMAIL_SENDER"), env("EMAIL_APP_PASSWORD"))
        smtp.send_message(msg)
    return msg["Message-ID"]


def _text_of(msg: email.message.Message) -> str:
    plain, html = [], []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        ctype = part.get_content_type()
        if part.get("Content-Disposition", "").startswith("attachment"):
            continue
        try:
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if ctype == "text/plain":
            plain.append(text)
        elif ctype == "text/html":
            html.append(text)
    if plain:
        return "\n".join(plain)
    raw = "\n".join(html)
    # on garde les liens (utile pour les liens de vérification)
    raw = re.sub(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', r"\2 (\1)", raw, flags=re.S | re.I)
    raw = re.sub(r"<(script|style).*?</\1>", " ", raw, flags=re.S | re.I)
    return unescape(re.sub(r"<[^>]+>", " ", raw))


def _decode(value: str) -> str:
    parts = email.header.decode_header(value or "")
    return "".join(p.decode(c or "utf-8", errors="replace") if isinstance(p, bytes) else p for p, c in parts)


def fetch_recent(hours: float = 24, folder: str = "INBOX", limit: int = 200) -> list[Mail]:
    since = datetime.now(UTC) - timedelta(hours=hours)
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    try:
        imap.login(env("EMAIL_SENDER"), env("EMAIL_APP_PASSWORD"))
        imap.select(folder, readonly=True)
        days = max(1, int(hours // 24) + 1)
        _, data = imap.uid("search", None, "X-GM-RAW", f'"newer_than:{days}d"')
        uids = data[0].split()[-limit:]
        mails = []
        for uid in reversed(uids):
            _, msg_data = imap.uid("fetch", uid, "(RFC822)")
            if not msg_data or not msg_data[0]:
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            try:
                date = parsedate_to_datetime(msg["Date"])
                if date.tzinfo is None:
                    date = date.replace(tzinfo=UTC)
            except Exception:
                date = datetime.now(UTC)
            if date < since:
                continue
            sender = parseaddr(msg.get("From", ""))[1].lower()
            mails.append(Mail(uid=uid.decode(), sender=sender, sender_domain=sender.split("@")[-1],
                              subject=_decode(msg.get("Subject", "")), date=date,
                              text=_text_of(msg)[:8000], message_id=msg.get("Message-ID", "")))
        return mails
    finally:
        try:
            imap.logout()
        except Exception:
            pass


CODE_RE = re.compile(
    r"(?:code|verification|vérification|confirm|otp|pin|passcode|sicherheitscode|bestätigungscode)"
    r"[^0-9]{0,40}?\b([0-9]{4,8}|(?=[A-Z0-9]*[0-9])[A-Z0-9]{6,8})\b",
    re.I,
)
LINK_RE = re.compile(r"https?://[^\s)\"'<>]+", re.I)
LINK_HINTS = ("verify", "verif", "confirm", "activate", "activation", "validate", "valider", "bestaetig",
              "bestätig", "magic", "login", "signin", "sign-in")


def extract_verification(text: str) -> dict:
    """Renvoie {'code': ..., 'link': ...} trouvés dans un e-mail de vérification."""
    out = {}
    match = CODE_RE.search(text)
    if match and not re.fullmatch(r"(19|20)\d\d", match.group(1)):
        out["code"] = match.group(1)
    for link in LINK_RE.findall(text):
        if any(h in link.lower() for h in LINK_HINTS) and "unsubscribe" not in link.lower():
            out["link"] = link.rstrip(".,;")
            break
    return out


def wait_for_verification(started: datetime, hints: list[str], timeout: int = 240) -> dict:
    """Attend un e-mail de vérification arrivé après `started` dont l'expéditeur ou l'objet
    contient un des indices (domaine de l'entreprise, nom de l'ATS…)."""
    hints = [h.lower() for h in hints if h]
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(15)
        try:
            mails = fetch_recent(hours=1, limit=30)
        except Exception:
            continue
        for m in mails:
            if m.date < started - timedelta(seconds=30):
                continue
            haystack = f"{m.sender} {m.subject}".lower()
            if hints and not any(h in haystack for h in hints):
                continue
            found = extract_verification(f"{m.subject}\n{m.text}")
            if found:
                return found
    return {}


LABEL = "Job Hunter"


def tidy_inbox(keep_latest_digest: bool = True) -> int:
    """Range la boîte : tous les e-mails des agents et tes commandes « JH … » vont sous le libellé
    « Job Hunter ». Seuls restent dans la boîte de réception le dernier point du jour et les alertes
    importantes (entretien, offre, réponse attendue). Rien n'est supprimé."""
    me = env("EMAIL_SENDER")
    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    moved = 0
    try:
        imap.login(me, env("EMAIL_APP_PASSWORD"))
        imap.create(f'"{LABEL}"')  # sans effet s'il existe déjà
        imap.select("INBOX")
        _, data = imap.uid("search", None, "X-GM-RAW", f'"from:{me} (subject:\\"[Job Hunter]\\" OR subject:JH)"')
        uids = data[0].split()
        if not uids:
            return 0
        subjects = {}
        for uid in uids:
            _, meta = imap.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (SUBJECT)])")
            subjects[uid] = _decode(email.message_from_bytes(meta[0][1]).get("Subject", "")) if meta and meta[0] else ""
        digests = [u for u in uids if "Point du jour" in subjects[u]]
        keep = set(digests[-1:]) if keep_latest_digest else set()
        for uid in uids:
            s = subjects[uid]
            important = any(k in s for k in ("Entretien", "Offre :", "Réponse attendue"))
            if uid in keep or important:
                imap.uid("store", uid, "+X-GM-LABELS", f'("{LABEL}")')
                continue
            imap.uid("store", uid, "+X-GM-LABELS", f'("{LABEL}")')
            imap.uid("store", uid, "-X-GM-LABELS", "(\\Inbox)")
            moved += 1
        return moved
    finally:
        try:
            imap.logout()
        except Exception:
            pass
