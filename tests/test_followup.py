from datetime import UTC, datetime, timedelta

from jobhunter import mail
from jobhunter.agents import followup
from jobhunter.models import Job, Status


def iso(days_ago):
    return (datetime.now(UTC) - timedelta(days=days_ago)).replace(microsecond=0).isoformat()


def test_match_and_classify_rejection():
    jobs = [Job(title="Data Analyst", company="Banque Pictet"), Job(title="BI Developer", company="Acme SA")]
    m = mail.Mail(uid="1", sender="talent@acme.ch", sender_domain="acme.ch", subject="Votre candidature BI Developer",
                  date=datetime.now(UTC), text="Malheureusement, nous avons retenu un autre profil.")
    job = followup.match_job(m, jobs)
    assert job.company == "Acme SA"
    assert followup.classify(m, job)["type"] == "rejection"


def test_followup_without_contact_sends_ready_message(db, monkeypatch):
    msgs = []
    monkeypatch.setattr(followup.notify, "message", lambda t, **k: msgs.append(t))
    job = Job(title="Data Analyst", company="Acme", applied_at=iso(8), status=Status.APPLIED.value, language="fr")
    db.save(job)
    assert followup.followups(db) == 1
    saved = db.get(job.id)
    assert saved.status == Status.FOLLOWED_UP.value and saved.followups == 1
    assert "Relance n°1 à faire" in msgs[0]


def test_ghosted_after_30_days(db):
    job = Job(title="Data Analyst", company="Acme", applied_at=iso(31), status=Status.FOLLOWED_UP.value, followups=2)
    db.save(job)
    followup.followups(db)
    assert db.get(job.id).status == Status.GHOSTED.value


def test_email_commands(db):
    job = Job(title="Data Analyst", company="Acme", status=Status.NEW.value)
    db.save(job)
    assert followup.run_command(db, "JH pause") == "agents en pause" and db.paused()
    followup.run_command(db, "JH reprise")
    assert not db.paused()
    assert "to_apply" in followup.run_command(db, f"JH postuler {job.id}")
    assert db.get(job.id).status == Status.TO_APPLY.value
    assert followup.run_command(db, "[Job Hunter] Point du jour") == ""
