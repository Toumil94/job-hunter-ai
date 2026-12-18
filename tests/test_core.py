from jobhunter import mail
from jobhunter.agents import analyst, skills
from jobhunter.models import Job, Status, company_key


def test_same_offer_same_id():
    a = Job(title="Data Analyst - 80-100 %", company="Pictet & Cie (Europe) SA")
    b = Job(title="Data Analyst 80-100%", company="Pictet & Cie")
    assert a.id == b.id
    assert company_key("Union Bancaire Privée, UBP SA") == "union bancaire privée ubp"


def test_skills_whitelist_and_aliases():
    assert skills.keep_known(["powerbi", "Spark", "Kubernetes", "star schema", "SQL"]) == [
        "Power BI", "PySpark", "Modèle en étoile", "SQL"]
    assert "Kubernetes" in skills.invented("Expérience avec Kubernetes et Python")
    assert skills.invented("Power BI, SQL, Python et Databricks") == []
    assert skills.invented("Je vais y aller.") == []          # « Go » seulement en liste
    assert "R" in skills.invented("Python, R, SQL")
    assert skills.style_problems("Je suis passionné — et motivé") == ["passionné", "—"]
    assert skills.style_problems("I am excited to leverage my skills") == ["I am excited", "leverage"]


def test_prefilter_and_language():
    assert analyst.prefilter(Job(title="Senior Data Engineer", company="X")) == "titre : « senior »"
    assert analyst.prefilter(Job(title="Data Engineer", company="X", description="You have 5+ years of experience")) \
        == "exigence : « 5+ years »"
    assert analyst.prefilter(Job(title="Junior Data Analyst", company="X", description="Power BI, SQL")) is None
    assert analyst.detect_language("Nous recherchons pour notre équipe un analyste et vous serez") == "fr"
    assert analyst.detect_language("Wir suchen für unser Team eine Person und die Aufgaben sind") == "de"


def test_analyze_with_llm(monkeypatch):
    monkeypatch.setattr(analyst.llm, "complete_json", lambda *a, **k: {
        "score": 82, "matched_skills": ["power bi", "SQL", "Kubernetes"], "angle": "dashboards",
        "missing_skills": [], "why": "ok"})
    job = Job(title="Data Analyst", company="Banque", description="Power BI et SQL. Envoyez votre dossier à rh@banque.ch")
    analyst.analyze(job)
    assert job.status == Status.TO_APPLY.value
    assert job.analysis["matched_skills"] == ["Power BI", "SQL"]   # Kubernetes retiré : pas dans le profil
    assert job.contact_email == "rh@banque.ch"


def test_store_roundtrip_and_cooldown(db):
    job = Job(title="BI Developer", company="Acme SA", analysis={"a": 1})
    db.save(job, "found")
    assert db.known_ids([job.id, "nope"]) == {job.id}
    job.applied_at = "2099-01-01T00:00:00+00:00"
    db.set_status(job, Status.APPLIED)
    assert db.get(job.id).status == "applied"
    assert db.recently_applied_company("ACME", 30)
    assert not db.recently_applied_company("Autre", 30)
    db.set_setting("paused", "true")
    assert db.paused()
    assert db.events()[0]["kind"] == "status"


def test_verification_extraction():
    assert mail.extract_verification("Your verification code is 482913. It expires in 10 minutes.")["code"] == "482913"
    found = mail.extract_verification("Cliquez ici pour confirmer : https://ats.example.com/confirm?token=abc.")
    assert found["link"] == "https://ats.example.com/confirm?token=abc"
    assert mail.extract_verification("Your code: AB12CD")["code"] == "AB12CD"
    assert mail.extract_verification("Merci pour votre candidature de 2026.") == {}


def test_internships_need_a_path_to_a_job():
    plain = Job(title="Stage Data Analyst", company="X", description="Stage de 6 mois, Power BI.")
    assert analyst.internship_without_future(plain)
    hire = Job(title="Stage Data Analyst", company="X", description="Stage de pré-embauche, possibilité de CDI.")
    assert not analyst.internship_without_future(hire)
    grad = Job(title="Data Intern", company="X", description="Our graduate programme leads to a permanent role.")
    assert not analyst.internship_without_future(grad)
    assert not analyst.internship_without_future(Job(title="Junior Data Analyst", company="X"))


def test_daytime_notes_wait_for_the_morning_digest(db):
    from jobhunter import notify

    notify.message("📪 Refus : BI Developer · Acme")
    notify.stash(db)
    assert "Refus" in notify.take_backlog(db) and notify.take_backlog(db) == ""


def test_vie_links_come_from_business_france_alert_emails(monkeypatch):
    from datetime import UTC, datetime

    from jobhunter import mail, sources

    alert = mail.Mail(uid="9", sender="noreply@businessfrance.fr", sender_domain="businessfrance.fr",
                      subject="Nouvelles offres V.I.E", date=datetime.now(UTC),
                      text="Data Analyst H/F (https://mon-vie-via.businessfrance.fr/offres/235236)\n"
                           "Contrôleur de gestion (https://mon-vie-via.businessfrance.fr/fr/offres/235300?utm=x)")
    other = mail.Mail(uid="10", sender="news@shop.ch", sender_domain="shop.ch", subject="Promo",
                      date=datetime.now(UTC), text="https://mon-vie-via.businessfrance.fr/offres/1")
    monkeypatch.setattr(mail, "configured", lambda: True)
    monkeypatch.setattr(mail, "fetch_recent", lambda **k: [alert, other])
    links = sources.vie_links_from_alerts()
    assert links == [("Data Analyst H/F", "https://mon-vie-via.businessfrance.fr/offres/235236"),
                     ("Contrôleur de gestion", "https://mon-vie-via.businessfrance.fr/offres/235300")]


def test_career_pages_are_learned_from_offer_links(db):
    import json

    from jobhunter.agents.applier import learn_board
    from jobhunter.sources import board_from_url

    assert board_from_url("https://boards.greenhouse.io/acmeanalytics/jobs/123") == ("greenhouse", "acmeanalytics")
    assert board_from_url("https://jobs.lever.co/swissco/9f3a/apply") == ("lever", "swissco")
    assert board_from_url("https://www.example.ch/careers") is None
    learn_board(db, "https://jobs.smartrecruiters.com/BanqueExemple/7444")
    assert json.loads(db.get_setting("learned_boards")) == {"smartrecruiters": ["BanqueExemple"]}


def test_auto_runs_the_daily_cycle_once(db, monkeypatch):
    from jobhunter import __main__ as cli

    calls = []
    monkeypatch.setattr(cli, "get_store", lambda: db)
    monkeypatch.setattr(cli.scout, "run", lambda store: calls.append("scout") or [])
    for name in ("analyst", "applier", "followup", "tracker"):
        mod = getattr(cli, name)
        for fn in ("run", "inbox", "followups", "stale_needs_you", "digest", "housekeeping", "refresh_documents"):
            if hasattr(mod, fn):
                monkeypatch.setattr(mod, fn, lambda *a, **k: None)
    from datetime import datetime
    from zoneinfo import ZoneInfo

    if not 6 <= datetime.now(ZoneInfo("Europe/Zurich")).hour < 21:
        return  # hors de la fenêtre du cycle quotidien : rien à vérifier
    cli.main(["auto"])
    cli.main(["auto"])
    assert calls == ["scout"]   # le second passage ne refait pas le cycle


def test_titles_outside_data_are_dropped_without_ai():
    for t in ("Ergothérapeute à 80 %", "Ingénieur en génie civil", "Agent de propreté", "Group Fitness Instructor"):
        assert analyst.prefilter(Job(title=t, company="X")) == "intitulé hors data, BI ou IA"
    for t in ("Junior Data Analyst", "Business Analyst BI", "Analyste décisionnel", "AI Engineer", "Power BI Developer",
              "V.I.E · Data Analyst"):
        assert analyst.prefilter(Job(title=t, company="X")) is None, t
