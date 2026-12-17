"""
Agent 3 · Tracker : tient la base de suivi et te fait le point chaque jour.

La base elle-même (Supabase ou SQLite) est mise à jour par chaque agent via store.save() ;
le Tracker calcule l'entonnoir, les statistiques et envoie le récapitulatif quotidien.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta

from .. import export, notify
from ..config import env, settings
from ..models import STATUS_LABELS_FR, Job, Status
from ..store import Store

FUNNEL = [Status.TO_APPLY, Status.READY, Status.NEEDS_YOU, Status.APPLIED, Status.FOLLOWED_UP,
          Status.INTERVIEW, Status.OFFER, Status.REJECTED, Status.GHOSTED]


def stats(jobs: list[Job]) -> dict:
    by_status = Counter(j.status for j in jobs)
    sent = [j for j in jobs if j.applied_at]
    answered = [j for j in sent if j.status in (Status.INTERVIEW.value, Status.OFFER.value, Status.REJECTED.value)]
    return {
        "total": len(jobs),
        "by_status": dict(by_status),
        "applied": len(sent),
        "response_rate": round(100 * len(answered) / len(sent)) if sent else 0,
        "interviews": by_status.get(Status.INTERVIEW.value, 0) + by_status.get(Status.OFFER.value, 0),
        "by_source": dict(Counter(j.source for j in jobs)),
    }


def _recent(jobs: list[Job], hours: int = 24) -> list[Job]:
    limit = datetime.now(UTC) - timedelta(hours=hours)
    return [j for j in jobs if j.found_at and datetime.fromisoformat(j.found_at) >= limit]


def refresh_documents(store: Store) -> None:
    """Nouveau modèle de CV, ou nouvelles règles : les dossiers pas encore envoyés sont refaits."""
    from .writer import TEMPLATE_VERSION, write

    for job in store.list([Status.READY.value]):
        if job.analysis.get("cv_template") != TEMPLATE_VERSION:
            job.cv_path = job.letter_path = ""
            job.analysis = {k: v for k, v in job.analysis.items() if k not in ("screenshot", "cv_template")}
            store.set_status(job, Status.TO_APPLY, reason="dossier refait (nouveau modèle de CV, nouveaux contrôles)")
    for job in store.list([Status.NEEDS_YOU.value])[:6]:
        if job.cv_path and job.analysis.get("cv_template") != TEMPLATE_VERSION:
            try:
                write(job, store)
            except Exception as exc:
                print(f"  ⚠️ dossier non refait : {type(exc).__name__}")


def housekeeping(store: Store) -> None:
    """Ne garde comme contact que de vraies adresses d'entreprise (jamais une alerte d'offres ou soi-même)."""
    from .analyst import internship_without_future
    from .followup import ALERT_SENDERS, NO_REPLY

    for job in store.list([s.value for s in (Status.NEW, Status.TO_APPLY, Status.READY, Status.NEEDS_YOU)]):
        if internship_without_future(job):
            job.analysis = {**job.analysis, "prefilter": "stage sans perspective d'embauche"}
            store.set_status(job, Status.OFF_TARGET, reason="stage sans perspective d'embauche")
    me = env("EMAIL_SENDER").lower()
    for job in store.list():
        email = (job.contact_email or "").lower()
        if email and (email == me or NO_REPLY.search(email) or any(a in email.split("@")[-1] for a in ALERT_SENDERS)):
            job.contact_email = ""
            store.save(job, "contact_cleared")


def digest(store: Store) -> str:
    jobs = store.list()
    s = stats(jobs)
    new = _recent(jobs)
    top = sorted([j for j in new if (j.score or 0) >= settings()["analysis"]["min_score_to_keep"]],
                 key=lambda j: -(j.score or 0))[:6]
    mode = "🟢 envoi réel" if settings()["apply"]["mode"] == "live" else "🧪 simulation"
    lines = [f"<b>☀️ Job Hunter · point du jour</b> ({mode})",
             f"🔎 {len(new)} nouvelles offres · 📨 {s['applied']} candidatures au total · "
             f"💬 {s['response_rate']} % de réponses · 🎤 {s['interviews']} entretien(s)"]
    if top:
        lines.append("\n<b>Meilleures offres du jour</b>")
        for j in top:
            lines.append(f"• {j.score}/100 · <a href=\"{notify.esc(j.url)}\">{notify.esc(j.label)}</a> · "
                         f"{STATUS_LABELS_FR[Status(j.status)]}")
    waiting = [j for j in jobs if j.status == Status.NEEDS_YOU.value]
    if waiting:
        lines.append(f"\n✋ <b>{len(waiting)} à finir par toi</b>")
        for j in waiting[:5]:
            lines.append(f"• <a href=\"{notify.esc(j.apply_url or j.url)}\">{notify.esc(j.label)}</a> : "
                         f"{notify.esc(j.notes[:80])}")
    funnel = " → ".join(f"{STATUS_LABELS_FR[st]} {s['by_status'].get(st.value, 0)}" for st in FUNNEL
                        if s["by_status"].get(st.value))
    if funnel:
        lines.append(f"\n📊 {funnel}")
    link = env("DASHBOARD_URL") or export.dashboard_link()
    if link:
        lines.append(f"\n📱 <a href=\"{notify.esc(link)}\">Ouvrir mon suivi</a> (lien personnel, ne pas partager)")
    lines.append("🕹️ Pilotage : envoie-toi un e-mail avec l'objet « JH pause », « JH reprise », "
                 "« JH postuler &lt;id&gt; » ou « JH ecarter &lt;id&gt; ».")
    backlog = notify.take_backlog(store)
    if backlog:
        lines.append("\n<b>Depuis hier</b>\n" + backlog)
    text = "\n".join(lines)
    if settings()["notify"]["daily_digest"]:
        notify._buffer.insert(0, text)
    return text
