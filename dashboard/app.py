"""
Dashboard de suivi des candidatures (Streamlit, pensé pour le téléphone).

Lancer en local :   streamlit run dashboard/app.py
En ligne (gratuit) : Streamlit Community Cloud, avec les secrets SUPABASE_URL, SUPABASE_SERVICE_KEY
                     et DASHBOARD_PASSWORD.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

st.set_page_config(page_title="Job Hunter AI", page_icon="🎯", layout="wide")

# Les secrets Streamlit deviennent des variables d'environnement pour le code des agents
try:
    for key, value in st.secrets.items():
        if isinstance(value, str):
            os.environ.setdefault(key, value)
except Exception:
    pass

from jobhunter.models import STATUS_LABELS_FR, Job, Status, now_iso  # noqa: E402
from jobhunter.store import get_store  # noqa: E402


# ----------------------------------------------------------------------------- accès
def gate() -> None:
    password = os.getenv("DASHBOARD_PASSWORD", "")
    if not password or st.session_state.get("ok"):
        return
    st.title("🎯 Job Hunter AI")
    typed = st.text_input("Mot de passe", type="password")
    if typed and typed == password:
        st.session_state.ok = True
        st.rerun()
    elif typed:
        st.error("Mot de passe incorrect")
    st.stop()


gate()
store = get_store()


@st.cache_data(ttl=60)
def load() -> list[dict]:
    return [j.to_row() for j in store.list(limit=3000)]


def refresh():
    load.clear()
    st.rerun()


def set_status(job: Job, status: Status, **extra):
    for k, v in extra.items():
        setattr(job, k, v)
    store.set_status(job, status, via="dashboard")
    refresh()


jobs = [Job.from_row(r) for r in load()]
df = pd.DataFrame([{**j.to_row(), "statut": STATUS_LABELS_FR.get(Status(j.status), j.status)} for j in jobs]) \
    if jobs else pd.DataFrame(columns=["id", "title", "company", "status", "statut", "score", "found_at"])

# ----------------------------------------------------------------------------- en-tête
st.title("🎯 Job Hunter AI")
paused = store.paused()
c1, c2 = st.columns([3, 1])
c1.caption("Scout → Analyste → Tracker → Rédacteur → Postulant → Relanceur")
if c2.toggle("⏸️ Pause", value=paused, help="Met en pause toute l'équipe d'agents") != paused:
    store.set_setting("paused", "false" if paused else "true")
    st.rerun()

applied = df[df["applied_at"].fillna("").astype(bool)] if "applied_at" in df else df.iloc[0:0]
answered = applied[applied["status"].isin(["interview", "offer", "rejected"])] if len(applied) else applied
week = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=7)
found_week = (pd.to_datetime(df["found_at"], utc=True, errors="coerce") >= week).sum() if len(df) else 0
kpis = [
    ("Offres (7 j)", int(found_week)),
    ("Candidatures", len(applied)),
    ("Réponses", f"{round(100 * len(answered) / len(applied)) if len(applied) else 0} %"),
    ("Entretiens", int(df["status"].isin(["interview", "offer"]).sum()) if len(df) else 0),
    ("À finir par toi", int((df["status"] == "needs_you").sum()) if len(df) else 0),
]
# Rangée compacte qui reste lisible sur téléphone (les st.metric s'empilent trop)
st.markdown(
    "<div style='display:flex;flex-wrap:wrap;gap:8px;margin:4px 0 12px'>" + "".join(
        f"<div style='flex:1 1 30%;min-width:96px;border:1px solid rgba(128,128,128,.25);border-radius:10px;"
        f"padding:8px 10px'><div style='font-size:12px;opacity:.7'>{label}</div>"
        f"<div style='font-size:24px;font-weight:700'>{value}</div></div>" for label, value in kpis) + "</div>",
    unsafe_allow_html=True)


# ----------------------------------------------------------------------------- fiche offre
def link(path: str, label: str):
    if path:
        try:
            st.link_button(label, store.file_url(path))
        except Exception:
            pass


def card(job: Job, key: str):
    title = f"{job.score if job.score is not None else '–'}/100 · {job.title} · {job.company}"
    with st.expander(title):
        a = job.analysis or {}
        st.write(f"**{STATUS_LABELS_FR.get(Status(job.status), job.status)}** · {job.location} · source {job.source}")
        if a.get("why"):
            st.write(a["why"])
        if a.get("matched_skills"):
            st.write("✅ " + ", ".join(a["matched_skills"]))
        if a.get("missing_skills"):
            st.write("➖ " + ", ".join(a["missing_skills"]))
        if job.notes:
            st.info(job.notes)
        b = st.columns(4)
        with b[0]:
            if job.apply_url or job.url:
                st.link_button("Offre", job.apply_url or job.url)
        with b[1]:
            link(job.cv_path, "CV")
        with b[2]:
            link(job.letter_path, "Lettre")
        with b[3]:
            link(a.get("screenshot", ""), "Capture")
        if job.letter_text:
            st.text_area("Lettre", job.letter_text, height=180, key=f"lt{key}")
        act = st.columns(5)
        if act[0].button("Postuler", key=f"go{key}", help="Le Postulant s'en occupe au prochain passage"):
            set_status(job, Status.TO_APPLY)
        if act[1].button("J'ai postulé", key=f"me{key}"):
            set_status(job, Status.APPLIED, applied_at=job.applied_at or now_iso())
        if act[2].button("Entretien", key=f"iv{key}"):
            set_status(job, Status.INTERVIEW)
        if act[3].button("Refus", key=f"rj{key}"):
            set_status(job, Status.REJECTED)
        if act[4].button("Écarter", key=f"sk{key}"):
            set_status(job, Status.SKIPPED)


tab_todo, tab_apps, tab_offers, tab_log = st.tabs(["À faire", "Candidatures", "Offres", "Journal"])

with tab_todo:
    todo = [j for j in jobs if j.status in ("needs_you", "ready")]
    to_decide = sorted([j for j in jobs if j.status == "new" and j.score], key=lambda j: -(j.score or 0))
    st.subheader(f"✋ À finir ou valider ({len(todo)})")
    for j in todo:
        card(j, j.id)
    st.subheader(f"🤔 À décider ({len(to_decide)})")
    for j in to_decide[:30]:
        card(j, "d" + j.id)

with tab_apps:
    if len(applied):
        funnel = applied["statut"].value_counts()
        st.bar_chart(funnel)
        view = applied[["title", "company", "statut", "score", "applied_at", "followups", "ats"]].copy()
        view["applied_at"] = view["applied_at"].str[:10]
        view = view.rename(columns={
            "title": "Poste", "company": "Entreprise", "statut": "Statut", "applied_at": "Envoyée le",
            "followups": "Relances", "ats": "Via"})
        st.dataframe(view, hide_index=True, use_container_width=True)
        for j in sorted([j for j in jobs if j.applied_at], key=lambda j: j.applied_at, reverse=True)[:40]:
            card(j, "a" + j.id)
    else:
        st.info("Aucune candidature envoyée pour l'instant.")

with tab_offers:
    statuses = st.multiselect("Statut", sorted(df["statut"].unique()) if len(df) else [])
    min_score = st.slider("Score minimum", 0, 100, 60)
    view = df.copy()
    if statuses:
        view = view[view["statut"].isin(statuses)]
    view = view[pd.to_numeric(view["score"], errors="coerce").fillna(0) >= min_score]
    st.dataframe(view[["score", "title", "company", "location", "statut", "source", "url"]].sort_values(
        "score", ascending=False), hide_index=True, use_container_width=True,
        column_config={"url": st.column_config.LinkColumn("Lien")})

with tab_log:
    events = store.events(limit=150)
    if events:
        names = {j.id: j.label for j in jobs}
        st.dataframe(pd.DataFrame([{"Quand": e["at"], "Offre": names.get(e.get("job_id"), ""), "Événement": e["kind"],
                                    "Détail": str(e.get("detail") or "")[:160]} for e in events]),
                     hide_index=True, use_container_width=True)

if st.button("🔄 Actualiser"):
    refresh()
