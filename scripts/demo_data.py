"""Remplit une base SQLite locale avec des offres fictives, pour essayer le dashboard sans clé.

    JOBHUNTER_DATA_DIR=/tmp/demo python scripts/demo_data.py && JOBHUNTER_DATA_DIR=/tmp/demo streamlit run dashboard/app.py
"""

import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobhunter.models import Job, Status  # noqa: E402
from jobhunter.store import SqliteStore  # noqa: E402

random.seed(4)
COMPANIES = ["Banque Lémanique", "Horlogerie Alpine", "Léman Logistics", "Helvetia Pharma Analytics",
             "Genève Retail Group", "Swiss Energy Data", "Nyon Insurance", "Lausanne Mobility Lab"]
TITLES = ["Junior Data Analyst", "BI Developer", "Data Engineer (junior)", "Business Analyst BI",
          "Analytics Engineer", "AI Engineer junior", "Power BI Consultant", "Data Quality Analyst"]
FAMILIES = ["bi", "data_analyst", "data_engineer", "ai_ml", "business_analyst"]
SKILLS = ["Power BI", "SQL", "Python", "Databricks", "DAX", "PySpark", "Azure", "RAG"]
MISSING = ["Airflow", "Kafka", "Allemand", "Snowflake avancé"]
FLOW = [Status.APPLIED, Status.APPLIED, Status.FOLLOWED_UP, Status.INTERVIEW, Status.REJECTED, Status.NEEDS_YOU,
        Status.READY, Status.NEW, Status.NEW, Status.OFF_TARGET, Status.TO_APPLY, Status.GHOSTED]

db = SqliteStore()
now = datetime.now(UTC)
for i in range(26):
    status = FLOW[i % len(FLOW)]
    days = random.randint(0, 25)
    job = Job(title=TITLES[(i + i // 8) % len(TITLES)], company=f"{COMPANIES[i % len(COMPANIES)]} (démo)",
              location=random.choice(["Genève", "Lausanne", "Nyon"]), url="https://example.com/offre",
              source=random.choice(["adzuna", "jooble", "greenhouse"]), score=random.randint(55, 93),
              found_at=(now - timedelta(days=days)).isoformat(), status=status.value, language="fr",
              analysis={"why": "Offre fictive de démonstration.", "role_family": random.choice(FAMILIES),
                        "matched_skills": random.sample(SKILLS, 3), "missing_skills": random.sample(MISSING, 1)})
    if status in (Status.APPLIED, Status.FOLLOWED_UP, Status.INTERVIEW, Status.REJECTED, Status.GHOSTED):
        job.applied_at = (now - timedelta(days=max(days - 1, 0))).isoformat()
        job.ats = random.choice(["greenhouse", "email", "company_site", "lever"])
    if status == Status.NEEDS_YOU:
        job.notes = "CAPTCHA à résoudre"
    db.save(job, "found", source=job.source)
    db.log(job.id, "analyzed", {"score": job.score, "status": status.value})
    if status not in (Status.NEW, Status.OFF_TARGET):
        db.log(job.id, "documents", {})
    db.log(job.id, "status", {"to": status.value})
print(f"Base de démo : {db.path}")
