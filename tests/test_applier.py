import pytest

from jobhunter import notify
from jobhunter.agents import applier
from jobhunter.agents.applier import form
from jobhunter.models import Job, Status

from .conftest import needs_browser


def answers(prompt, **kw):
    if "Tu contrôles" in prompt:   # contrôle final de la page par l'IA
        if "Just a moment" in prompt or "human" in prompt:
            return {"state": "bot_check", "reason": "page anti-robot"}
        return {"state": "confirmation" if "compter la candidature" in prompt else "form_ready"}
    out = {}
    for line in prompt.splitlines():
        if line.startswith("- id="):
            fid = line.split()[1][3:]
            if "permit" in line:
                out[fid] = "Yes"
            elif "hybrid" in line:
                out[fid] = "Yes"
            elif "privacy" in line:
                out[fid] = "yes"
            else:
                out[fid] = "no"
    return out


@pytest.fixture
def ready_job(db, site, monkeypatch):
    monkeypatch.setattr(form.llm, "available", lambda: True)
    monkeypatch.setattr(form.llm, "complete_json", lambda p, **k: answers(p))
    monkeypatch.setenv("CANDIDATE_PHONE", "+41 00 000 00 00")
    monkeypatch.setenv("CANDIDATE_EMAIL", "candidat@example.com")
    sent = []
    monkeypatch.setattr(notify, "photo", lambda *a, **k: sent.append("photo"))
    monkeypatch.setattr(notify, "message", lambda *a, **k: sent.append("msg"))
    monkeypatch.setattr(notify, "document", lambda *a, **k: sent.append("doc"))
    monkeypatch.setattr(notify, "send_now", lambda *a, **k: sent.append("now"))
    job = Job(title="Junior Data Analyst", company="Exemple Bank", url=f"{site}/offer.html", score=88,
              language="en", status=Status.TO_APPLY.value, analysis={"matched_skills": ["Power BI", "SQL"]})
    db.save(job)
    return job, sent


@needs_browser
def test_dry_run_fills_without_sending(db, ready_job):
    job, sent = ready_job
    assert applier.apply(job, db) == Status.READY.value
    assert job.apply_url.endswith("/form.html")           # a suivi « Apply » depuis l'annonce
    assert job.analysis["screenshot"] and "now" not in sent   # pas d'e-mail : visible dans le suivi


@needs_browser
def test_live_submits(db, ready_job, monkeypatch):
    monkeypatch.setenv("APPLY_MODE", "live")
    from jobhunter import config

    config.settings.cache_clear()
    job, _ = ready_job
    assert applier.apply(job, db) == Status.APPLIED.value
    assert db.get(job.id).applied_at


@needs_browser
def test_captcha_hands_over(db, ready_job, site):
    job, sent = ready_job
    job.url = f"{site}/captcha.html"
    assert applier.apply(job, db) == "needs_you"
    assert "CAPTCHA" in db.get(job.id).notes
    assert db.get(job.id).status == "needs_you" and job.cv_path   # CV et lettre dispo dans le suivi


def test_guards(db, ready_job, monkeypatch):
    job, _ = ready_job
    db.set_setting("paused", "true")
    assert "pause" in applier.guard(job, db)
    db.set_setting("paused", "false")
    other = Job(title="BI Analyst", company="Exemple Bank", applied_at="2099-01-01T00:00:00+00:00",
                status=Status.APPLIED.value)
    db.save(other)
    assert "déjà postulé" in applier.guard(job, db)


@needs_browser
def test_cookie_banner_is_dismissed(db, ready_job, site, monkeypatch):
    monkeypatch.setenv("APPLY_MODE", "live")
    from jobhunter import config

    config.settings.cache_clear()
    job, _ = ready_job
    job.url = f"{site}/cookie.html"
    assert applier.apply(job, db) == Status.APPLIED.value


@needs_browser
def test_green_light_sends_even_in_dry_run(db, ready_job):
    job, _ = ready_job
    from jobhunter.agents import followup

    followup.run_command(db, f"JH postuler {job.id}")
    job = db.get(job.id)
    assert applier.apply(job, db) == Status.APPLIED.value


@needs_browser
def test_bot_check_page_is_never_called_ready(db, ready_job, site):
    job, _ = ready_job
    job.url = f"{site}/botcheck.html"
    assert applier.apply(job, db) == "needs_you"
    assert "robot" in db.get(job.id).notes


@needs_browser
def test_page_without_real_form_is_not_ready(db, ready_job, site):
    job, _ = ready_job
    job.url = f"{site}/noform.html"
    assert applier.apply(job, db) == "needs_you"
