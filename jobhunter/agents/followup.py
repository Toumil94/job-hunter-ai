"""
Agent 6 · Relanceur : lit ta boîte mail, met le suivi à jour et relance au bon moment.

- inbox()     : toutes les 2 h, classe les réponses (accusé, refus, entretien, demande d'info)
                et met à jour le statut de la candidature correspondante.
- followups() : chaque jour, relance à J+7 puis J+14 (e-mail si on a l'adresse d'un humain,
                sinon un message LinkedIn prêt à copier t'est envoyé), et passe en « Sans réponse » à J+30.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from .. import llm, mail, notify
from ..config import env, full_name, profile, settings
from ..models import Job, Status, company_key, now_iso
from ..store import Store
from . import skills
from .applier import live

TRACKED = [Status.APPLIED, Status.FOLLOWED_UP, Status.INTERVIEW, Status.READY, Status.NEEDS_YOU]
ATS_SENDERS = ("greenhouse", "lever", "smartrecruiters", "workable", "workday", "successfactors", "personio",
               "recruitee", "teamtailor", "umantis", "abacus", "softgarden", "jobs.ch", "jobup", "myworkday")
# Alertes et newsletters d'offres : jamais une réponse à une candidature
ALERT_SENDERS = ("linkedin.", "indeed.", "adzuna.", "jooble.", "glassdoor.", "jobs.ch", "jobup.ch", "jobscout24",
                 "monster.", "stepstone.", "xing.", "welcometothejungle", "talent.com", "careerjet", "jobrapido")
NO_REPLY = re.compile(r"no-?reply|do-?not-?reply|notification|mailer|ne-pas-repondre", re.I)


def match_job(m: mail.Mail, jobs: list[Job]) -> Job | None:
    """Associe un e-mail à une candidature : domaine, nom de l'entreprise ou intitulé du poste."""
    if any(a in m.sender_domain for a in ALERT_SENDERS):
        return None
    haystack = f"{m.subject} {m.text[:3000]}".lower()
    ats_mail = any(a in m.sender_domain for a in ATS_SENDERS)
    best, best_score = None, 0
    for job in jobs:
        if job.found_at and m.date.isoformat() < job.found_at:
            continue  # e-mail antérieur à l'offre : sans rapport
        key = company_key(job.company)
        token = key.split()[0] if key else ""
        score = 0
        if job.contact_email and job.contact_email.lower() == m.sender:
            score += 5
        if len(token) > 2 and token in m.sender_domain:
            score += 4
        if key and key in haystack:
            score += 2
        if job.title.lower()[:40] in haystack:
            score += 2
        # il faut l'expéditeur de l'entreprise, ou un ATS qui cite l'entreprise ET le poste
        strong = score >= 4 or (ats_mail and score >= 4)
        if strong and score > best_score:
            best, best_score = job, score
    return best


CLASSIFY = """E-mail reçu par un candidat :
De : {sender}
Objet : {subject}
{text}

Il concerne sa candidature « {title} » chez {company}. Renvoie ce JSON :
{{"type": "ack" | "rejection" | "interview" | "offer" | "info_request" | "verification" | "other",
  "summary": "résumé en 1 phrase en français",
  "action": "ce que le candidat doit faire, ou vide",
  "date": "date/heure d'entretien proposée si présente, sinon vide"}}"""


def classify(m: mail.Mail, job: Job) -> dict:
    if not llm.available():
        low = f"{m.subject} {m.text}".lower()
        if re.search(r"malheureusement|regret|unfortunately|not (be )?moving forward|leider|pas retenu", low):
            return {"type": "rejection", "summary": m.subject}
        if re.search(r"entretien|interview|vorstellungsgespräch|rencontrer", low):
            return {"type": "interview", "summary": m.subject}
        return {"type": "ack", "summary": m.subject}
    return llm.complete_json(CLASSIFY.format(sender=m.sender, subject=m.subject, text=m.text[:3000],
                                             title=job.title, company=job.company), max_tokens=400)


COMMANDS = {
    "pause": None, "reprise": None, "reprendre": None,
    "postuler": Status.TO_APPLY, "envoyer": Status.TO_APPLY, "preparer": Status.TO_APPLY, "préparer": Status.TO_APPLY,
    "ecarter": Status.SKIPPED, "écarter": Status.SKIPPED,
    "postule": Status.APPLIED, "entretien": Status.INTERVIEW, "refus": Status.REJECTED,
}


def run_command(store: Store, subject: str) -> str:
    """Pilotage par e-mail : un e-mail à toi-même dont l'objet commence par « JH ».
    Ex. « JH pause », « JH reprise », « JH postuler 3f2a9c1b7d4e », « JH ecarter <id> »."""
    words = subject.split()
    if len(words) < 2 or words[0].upper() != "JH":
        return ""
    cmd = words[1].lower()
    if cmd not in COMMANDS:
        return f"commande inconnue : {cmd}"
    if cmd == "pause":
        store.set_setting("paused", "true")
        return "agents en pause"
    if cmd in ("reprise", "reprendre"):
        store.set_setting("paused", "false")
        return "agents relancés"
    if len(words) < 3:
        return "identifiant d'offre manquant"
    job = store.get(words[2].strip())
    if not job:
        return f"offre {words[2]} introuvable"
    status = COMMANDS[cmd]
    if cmd in ("postuler", "envoyer"):
        # ton feu vert : cette candidature part vraiment, même en mode simulation
        job.analysis = {**job.analysis, "approved": True}
    if status == Status.APPLIED:
        job.applied_at = job.applied_at or now_iso()
    store.set_status(job, status, via="email_command")
    return f"{job.label} → {status.value}"


def inbox(store: Store, hours: float = 26) -> int:
    if not mail.configured():
        print("📭 Relanceur : Gmail non configuré")
        return 0
    jobs = store.list([s.value for s in TRACKED])
    seen = set(filter(None, store.get_setting("seen_mails", "").split(",")))
    me = env("EMAIL_SENDER").lower()
    mine = {a.lower() for a in (me, env("EMAIL_RECIPIENT"), env("CANDIDATE_EMAIL"),
                                str((profile().get("contact") or {}).get("email", ""))) if a}
    handled = 0
    for m in mail.fetch_recent(hours=hours):
        if m.uid in seen:
            continue
        if m.sender in mine:
            seen.add(m.uid)
            for line in [m.subject, *m.text.splitlines()[:3]]:
                done = run_command(store, line.replace("Re:", "").replace("RE:", "").strip())
                if done:
                    print(f"  🕹️ commande : {done.split(' → ')[-1]}")
                    break
            continue
        seen.add(m.uid)
        job = match_job(m, jobs)
        if not job:
            continue
        try:
            result = classify(m, job)
        except Exception:
            continue
        kind = result.get("type", "other")
        job.last_contact_at = m.date.replace(microsecond=0).isoformat()
        if kind in ("ack", "interview", "info_request") and not NO_REPLY.search(m.sender) and \
                not any(a in m.sender_domain for a in ATS_SENDERS):
            job.contact_email = m.sender  # un humain de l'entreprise : c'est à lui qu'on relancera
        store.log(job.id, "email", {"type": kind, "from": m.sender, "subject": m.subject,
                                    "summary": result.get("summary", "")})
        label = notify.esc(job.label)
        summary = notify.esc(result.get("summary", m.subject))
        if kind == "rejection":
            store.set_status(job, Status.REJECTED, via="email")
            notify.message(f"📪 Refus : {label}\n<i>{summary}</i>")
        elif kind == "interview":
            store.set_status(job, Status.INTERVIEW, via="email", date=result.get("date", ""))
            notify.message(f"🎉 <b>Entretien</b> : {label}\n{summary}\n👉 {notify.esc(result.get('action', ''))}",
                           urgent=True, subject=f"🎉 Entretien : {job.company}")
        elif kind == "offer":
            store.set_status(job, Status.OFFER, via="email")
            notify.message(f"🏆 <b>Offre reçue</b> : {label}\n{summary}", urgent=True,
                           subject=f"🏆 Offre : {job.company}")
        elif kind == "info_request":
            store.save(job, "info_request")
            notify.message(f"❓ <b>Le recruteur attend une réponse</b> : {label}\n{summary}\n"
                           f"👉 {notify.esc(result.get('action', ''))}", urgent=True,
                           subject=f"❓ Réponse attendue : {job.company}")
        elif kind == "ack" and job.status in (Status.READY.value, Status.NEEDS_YOU.value):
            # Tu as fini la candidature toi-même : l'accusé de réception le confirme
            job.applied_at = job.applied_at or job.last_contact_at
            store.set_status(job, Status.APPLIED, via="ack_email")
        else:
            store.save(job)
        handled += 1
    store.set_setting("seen_mails", ",".join(sorted(seen)[-500:]))
    print(f"📬 Relanceur : {handled} réponse(s) traitée(s)")
    return handled


FOLLOWUP = """Écris une relance courte (60 à 90 mots) en {lang} pour la candidature de {name} au poste
« {title} » chez {company}, envoyée il y a {days} jours. Relance n°{n}.
Ton simple et poli, sans insister, sans formule creuse ni tiret long. Rappelle en une phrase un point
concret du parcours lié au poste : {angle}. Termine par « {closing} » et le prénom nom.
Renvoie {{"subject": "...", "body": "..."}}"""


def _days_since(iso: str) -> float:
    if not iso:
        return 0
    return (datetime.now(UTC) - datetime.fromisoformat(iso)).total_seconds() / 86400


def followups(store: Store) -> int:
    cfg = settings()["followup"]
    sent = 0
    for job in store.list([Status.APPLIED.value, Status.FOLLOWED_UP.value]):
        since_apply = _days_since(job.applied_at)
        quiet = _days_since(job.last_contact_at or job.applied_at)
        if since_apply >= cfg["ghosted_after_days"] and quiet >= cfg["ghosted_after_days"] - 5:
            store.set_status(job, Status.GHOSTED)
            continue
        due = (job.followups == 0 and since_apply >= cfg["first_after_days"]) or \
              (job.followups == 1 and since_apply >= cfg["second_after_days"])
        if not due or quiet < 5:
            continue
        n = job.followups + 1
        lang = "français" if job.language == "fr" else "English"
        draft = {"subject": f"Relance : {job.title}", "body": ""}
        if llm.available():
            try:
                draft = llm.complete_json(FOLLOWUP.format(
                    lang=lang, name=full_name(), title=job.title, company=job.company, days=int(since_apply), n=n,
                    angle=job.analysis.get("angle", ""),
                    closing="Meilleures salutations" if job.language == "fr" else "Kind regards"), max_tokens=500)
            except Exception:
                pass
        body = draft.get("body", "")
        if not body or skills.invented(body) or skills.style_problems(body):
            body = (f"Madame, Monsieur,\n\nJe reviens vers vous au sujet de ma candidature au poste de "
                    f"{job.title}, envoyée le {job.applied_at[:10]}. Le poste m'intéresse toujours beaucoup et je reste "
                    f"disponible pour un échange.\n\nMeilleures salutations,\n{full_name()}") if job.language == "fr" else (
                    f"Dear Hiring Manager,\n\nI am following up on my application for the {job.title} position, sent on "
                    f"{job.applied_at[:10]}. I am still very interested and available for a call.\n\n"
                    f"Kind regards,\n{full_name()}")
        human = job.contact_email and not NO_REPLY.search(job.contact_email)
        if human and live(job):
            mail.send(job.contact_email, draft.get("subject") or f"Relance : {job.title}", body,
                      reply_to_msgid=job.analysis.get("message_id", ""))
            job.followups = n
            job.last_contact_at = now_iso()
            store.set_status(job, Status.FOLLOWED_UP, n=n, to=job.contact_email)
            notify.message(f"🔁 Relance n°{n} envoyée : {notify.esc(job.label)}", silent=True)
        else:
            job.followups = n
            store.set_status(job, Status.FOLLOWED_UP, n=n, manual=True)
            notify.message(f"🔁 <b>Relance n°{n} à faire</b> : {notify.esc(job.label)}\n"
                           f"Pas d'adresse directe. Message prêt pour LinkedIn ou le recruteur :\n\n"
                           f"<code>{notify.esc(body)}</code>")
        sent += 1
    print(f"🔁 Relanceur : {sent} relance(s)")
    return sent


def stale_needs_you(store: Store, days: int = 5) -> None:
    """Rappel : les dossiers « à finir par toi » qui traînent."""
    old = [j for j in store.list([Status.NEEDS_YOU.value]) if _days_since(j.updated_at) >= days]
    if old:
        lines = "\n".join(f"• <a href=\"{notify.esc(j.apply_url or j.url)}\">{notify.esc(j.label)}</a>" for j in old[:8])
        notify.message(f"⏳ {len(old)} candidature(s) attendent ton dernier clic :\n{lines}", silent=True)

