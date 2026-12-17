"""
Publication des données pour les pages du portfolio (hébergées sur Netlify, sans serveur).

- public/stats.json        : chiffres anonymes pour la page vitrine (aucun nom d'entreprise).
- private/data.enc.json    : tout le suivi, chiffré en AES-256-GCM.
- private/docs/<id>-*.enc  : CV, lettre et capture des derniers dossiers, chiffrés aussi.

La clé est dérivée d'un secret (DASHBOARD_KEY, sinon EMAIL_APP_PASSWORD) : elle n'est jamais publiée.
Elle voyage uniquement dans le lien du dashboard envoyé dans ta boîte mail, après le « # »
(cette partie de l'adresse n'est jamais transmise au serveur).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .config import env, settings
from .models import Job, Status, company_key
from .store import Store

DASHBOARD_URL = "https://toumilyes.netlify.app/job-hunter/suivi/"
SHOWCASE_URL = "https://toumilyes.netlify.app/job-hunter/"
AGENT_OF_EVENT = {"found": "Scout", "analyzed": "Analyste", "documents": "Rédacteur", "email": "Relanceur"}


def key() -> bytes | None:
    secret = env("DASHBOARD_KEY") or env("EMAIL_APP_PASSWORD")
    return hashlib.sha256(f"job-hunter-dashboard:{secret}".encode()).digest() if secret else None


def dashboard_link() -> str:
    k = key()
    return f"{DASHBOARD_URL}#k={base64.urlsafe_b64encode(k).decode().rstrip('=')}" if k else ""


def encrypt(data: bytes, k: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    iv = os.urandom(12)
    ct = AESGCM(k).encrypt(iv, data, None)
    return json.dumps({"v": 1, "iv": base64.b64encode(iv).decode(), "ct": base64.b64encode(ct).decode()}).encode()


def decrypt(blob: bytes, k: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    d = json.loads(blob)
    return AESGCM(k).decrypt(base64.b64decode(d["iv"]), base64.b64decode(d["ct"]), None)


# ----------------------------------------------------------------------------- stats publiques
def _anon_title(job: Job) -> str:
    title = job.title
    for word in {job.company, *company_key(job.company).split()}:
        if word and len(word) > 2:
            title = re.sub(re.escape(word), "", title, flags=re.I)
    title = re.sub(r"\s*[-–|@·,]\s*$", "", re.sub(r"\s{2,}", " ", title)).strip(" -–|@·,")
    return title[:60] or "Poste data"


def _day(iso: str) -> str:
    return (iso or "")[:10]


def _from_company(sender: str, job: Job) -> bool:
    """N'affiche que les e-mails qui viennent vraiment de l'entreprise (garde-fou du flux public)."""
    token = (company_key(job.company).split() or [""])[0]
    return bool(sender) and (sender == job.contact_email or (len(token) > 2 and token in sender.split("@")[-1]))


def public_stats(store: Store) -> dict:
    jobs = store.list(limit=5000)
    now = datetime.now(UTC)
    days = [(now - timedelta(days=i)).date().isoformat() for i in range(29, -1, -1)]
    found = Counter(_day(j.found_at) for j in jobs)
    kept = Counter(_day(j.found_at) for j in jobs if (j.score or 0) >= settings()["analysis"]["min_score_to_apply"])
    st = Counter(j.status for j in jobs)
    scored = [j for j in jobs if j.score is not None and not j.analysis.get("prefilter")]
    hist = [0] * 10
    for j in scored:
        hist[min(9, (j.score or 0) // 10)] += 1
    families = Counter(j.analysis.get("role_family", "other") for j in scored)
    skills_hit = Counter(s for j in scored for s in j.analysis.get("matched_skills", []))
    skills_miss = Counter(s for j in scored for s in j.analysis.get("missing_skills", []))
    sent = [j for j in jobs if j.applied_at]
    answered = [j for j in sent if j.status in (Status.INTERVIEW.value, Status.OFFER.value, Status.REJECTED.value)]
    names = {j.id: j for j in jobs}
    feed = []
    for e in store.events(limit=300):
        job = names.get(e.get("job_id"))
        if not job:
            continue
        kind, d = e["kind"], e.get("detail") or {}
        if kind == "found":
            agent, text = "Scout", f"{_anon_title(job)} trouvée via {d.get('source', job.source)}"
        elif kind == "analyzed" and job.analysis.get("prefilter"):
            agent, text = "Analyste", f"{_anon_title(job)} écartée sans IA ({job.analysis['prefilter']})"
        elif kind == "analyzed":
            agent, text = "Analyste", f"{_anon_title(job)} notée {d.get('score')}/100"
        elif kind == "documents":
            agent, text = "Rédacteur", f"CV et lettre prêts pour {_anon_title(job)}"
        elif kind == "status" and d.get("to") in ("ready", "applied", "needs_you"):
            agent = "Postulant"
            text = {"ready": "formulaire rempli (simulation)", "applied": "candidature envoyée",
                    "needs_you": "dossier transmis à Lyes"}[d["to"]] + f" · {_anon_title(job)}"
        elif kind == "email" and d.get("type") in ("ack", "info_request") and _from_company(d.get("from", ""), job):
            agent = "Relanceur"
            text = {"ack": "accusé de réception classé", "info_request": "le recruteur attend une réponse"}[d["type"]]
            text += f" · {_anon_title(job)}"
        elif kind == "status" and d.get("to") in ("followed_up", "interview", "rejected", "offer"):
            agent, text = "Relanceur", {"followed_up": "relance", "interview": "invitation à un entretien",
                                        "rejected": "réponse négative classée", "offer": "offre reçue"}[d["to"]]
            text += f" · {_anon_title(job)}"
        else:
            continue
        if feed and feed[-1]["text"] == text:
            continue
        feed.append({"at": e["at"], "agent": agent, "text": text})
        if len(feed) >= 30:
            break
    analysed = [j for j in jobs if j.score is not None]
    return {
        "generated_at": now.replace(microsecond=0).isoformat(),
        "mode": settings()["apply"]["mode"],
        "totals": {
            "found": len(jobs), "analysed": len(analysed),
            "prefiltered": sum(1 for j in jobs if j.analysis.get("prefilter")),
            "retained": sum(1 for j in jobs if (j.score or 0) >= settings()["analysis"]["min_score_to_apply"]),
            "documents": sum(1 for j in jobs if j.cv_path),
            "forms_filled": st.get("ready", 0), "applied": len(sent), "needs_you": st.get("needs_you", 0),
            "followups": sum(j.followups for j in jobs),
            "response_rate": round(100 * len(answered) / len(sent)) if sent else 0,
            "interviews": st.get("interview", 0) + st.get("offer", 0),
        },
        "daily": [{"date": d, "found": found.get(d, 0), "retained": kept.get(d, 0)} for d in days],
        "score_hist": hist,
        "families": dict(families.most_common()),
        "sources": dict(Counter(j.source for j in jobs).most_common()),
        "top_skills_matched": skills_hit.most_common(10),
        "top_skills_missing": skills_miss.most_common(8),
        "feed": feed,
    }


# ----------------------------------------------------------------------------- données privées
PRIVATE_FIELDS = ["id", "title", "company", "location", "url", "apply_url", "source", "found_at", "language",
                  "score", "status", "ats", "contact_email", "applied_at", "last_contact_at", "followups", "notes",
                  "letter_text", "updated_at"]
ANALYSIS_FIELDS = ["why", "matched_skills", "missing_skills", "red_flags", "angle", "role_family", "prefilter", "approved",
                   "ai_written", "keywords_covered"]


def private_data(store: Store, docs: dict[str, dict]) -> dict:
    jobs = []
    for j in store.list(limit=3000):
        row = {k: getattr(j, k) for k in PRIVATE_FIELDS}
        row["analysis"] = {k: j.analysis.get(k) for k in ANALYSIS_FIELDS if j.analysis.get(k) not in (None, "", [])}
        row["docs"] = docs.get(j.id, {})
        jobs.append(row)
    return {"generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
            "mode": settings()["apply"]["mode"], "paused": store.paused(), "me": env("EMAIL_SENDER"),
            "jobs": jobs, "events": store.events(limit=300)}


def write(store: Store, out: Path, max_docs: int = 25) -> None:
    out = Path(out)
    (out / "public").mkdir(parents=True, exist_ok=True)
    (out / "public" / "stats.json").write_text(json.dumps(public_stats(store), ensure_ascii=False, indent=1))
    k = key()
    if not k:
        print("🔒 Pas de clé : données privées non publiées")
        return
    docs_dir = out / "private" / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    docs: dict[str, dict] = {}
    recent = sorted([j for j in store.list(limit=3000) if j.cv_path], key=lambda j: j.updated_at, reverse=True)
    for j in recent[:max_docs]:
        entry = {}
        for label, path in (("cv", j.cv_path), ("letter", j.letter_path), ("shot", j.analysis.get("screenshot", ""))):
            if not path:
                continue
            try:
                blob = store.get_file(path)
            except Exception:
                continue
            name = f"{j.id}-{label}.enc"
            (docs_dir / name).write_bytes(encrypt(blob, k))
            entry[label] = {"file": name, "name": Path(path).name}
        docs[j.id] = entry
    payload = json.dumps(private_data(store, docs), ensure_ascii=False).encode()
    (out / "private" / "data.enc.json").write_bytes(encrypt(payload, k))
    print(f"📤 Export : stats publiques + {len(docs)} dossiers chiffrés")
