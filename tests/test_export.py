import json

from jobhunter import export
from jobhunter.models import Job, Status


def test_export_public_is_anonymous_and_private_is_encrypted(db, tmp_path, monkeypatch):
    monkeypatch.setenv("EMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")
    job = Job(title="Data Analyst chez Pictet", company="Pictet", score=81, status=Status.READY.value,
              analysis={"matched_skills": ["SQL"], "role_family": "data_analyst"}, source="adzuna")
    db.save(job, "found", source="adzuna")
    db.put_file(f"{job.id}/CV.pdf", b"%PDF-1.4 test", "application/pdf")
    job.cv_path = f"{job.id}/CV.pdf"
    db.save(job, "analyzed", score=81)
    export.write(db, tmp_path / "out")

    public = (tmp_path / "out/public/stats.json").read_text()
    assert "Pictet" not in public
    stats = json.loads(public)
    assert stats["totals"]["retained"] == 1 and stats["feed"][0]["agent"] == "Analyste"

    blob = (tmp_path / "out/private/data.enc.json").read_bytes()
    assert b"Pictet" not in blob
    data = json.loads(export.decrypt(blob, export.key()))
    assert data["jobs"][0]["company"] == "Pictet"
    doc = data["jobs"][0]["docs"]["cv"]["file"]
    assert export.decrypt((tmp_path / "out/private/docs" / doc).read_bytes(), export.key()).startswith(b"%PDF")
    assert export.dashboard_link().startswith(export.DASHBOARD_URL + "#k=")
