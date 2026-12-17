from pypdf import PdfReader

from jobhunter.agents import writer
from jobhunter.models import Job

from .conftest import needs_browser


def job():
    return Job(title="Junior Data Engineer", company="Acme Analytics AG", location="Lausanne", language="en",
               description="Junior data engineer with SQL, PySpark, Azure Data Factory and dbt.",
               analysis={"matched_skills": ["SQL", "Spark", "dbt"]})


def test_guard_catches_inventions():
    issues = writer.problems("I built Kafka pipelines that cut costs by 75% and I am passionate.", job())
    assert any("Kafka" in i for i in issues)
    assert any("75" in i for i in issues)
    assert any("passionate" in i for i in issues)
    assert writer.problems("I prepared data with SQL and PySpark on Databricks for 3 years.", job()) == []


def test_ai_output_rejected_then_fallback(monkeypatch):
    calls = []

    def fake(*a, **k):
        calls.append(1)
        return {"summary": "Expert Kubernetes engineer.", "letter": {"paragraphs": ["x"]}}

    monkeypatch.setattr(writer.llm, "available", lambda: True)
    monkeypatch.setattr(writer.llm, "complete_json", fake)
    plan = writer.tailor(job(), "en")
    assert len(calls) == 2 and plan["generated"] is False
    assert plan["top_skills"][:3] == ["SQL", "PySpark", "dbt"]


@needs_browser
def test_pdf_documents(db):
    j = job()
    writer.write(j, db)
    text = "".join(p.extract_text() for p in PdfReader(db.files / j.cv_path).pages)
    assert "Lyes" in text and "PySpark" in text and "Skills" in text   # texte réel, lisible par un ATS
    assert len(PdfReader(db.files / j.cv_path).pages) == 2
    assert "Cover_letter" in j.letter_path and j.letter_text


def test_cv_language_follows_the_offer():
    j = job()
    j.language, j.analysis = "fr", {"offer_language": "en"}
    assert writer.cv_lang(j) == "en"          # l'IA a lu l'annonce : elle est en anglais
    j.analysis = {"offer_language": "de"}
    assert writer.cv_lang(j) == "en"
    j.analysis = {"offer_language": "fr"}
    assert writer.cv_lang(j) == "fr"
