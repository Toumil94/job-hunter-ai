"""
Garde-fou « zéro invention » : la liste blanche des compétences vient du profil maître.
Tout ce que les agents écrivent est vérifié contre elle.
"""

from __future__ import annotations

import re
from functools import lru_cache

from ..config import profile

# Technologies courantes dans les offres data. Si l'une d'elles apparaît dans un texte
# généré et n'est pas dans la liste blanche, le texte est refusé.
TECH_VOCABULARY = [
    "Airflow", "Kafka", "Flink", "Hadoop", "Hive", "Spark Streaming", "Kubernetes", "Docker", "Terraform",
    "AWS", "Amazon Web Services", "GCP", "Google Cloud", "BigQuery", "Redshift", "Synapse", "Microsoft Fabric",
    "Fabric", "Purview", "Collibra", "Informatica", "Alteryx", "SSIS", "SSAS", "SSRS", "Looker", "Qlik Sense",
    "MicroStrategy", "SAS", "SPSS", "Stata", "MATLAB", "Java", "Scala", "C#", ".NET", "JavaScript", "TypeScript",
    "React", "Node.js", "Go", "Rust", "Kotlin", "R", "TensorFlow", "PyTorch", "Keras", "scikit-learn",
    "XGBoost", "MLflow", "Kubeflow", "SageMaker", "Vertex AI", "Azure ML", "Hugging Face", "MongoDB",
    "Cassandra", "Oracle", "PostgreSQL", "MySQL", "SQL Server", "Elasticsearch", "Neo4j", "Power Apps",
    "Power Automate", "Salesforce", "SAP HANA", "SAP BW", "Snowpark", "Delta Live Tables", "Unity Catalog",
    "Computer Vision", "Deep Learning", "MLOps", "Linux", "Bash", "VBA", "Excel VBA", "Jenkins", "GitLab",
]


@lru_cache
def whitelist() -> list[str]:
    return [item for group in profile()["skills"] for item in group["items"]] + list(profile().get("extra_allowed") or [])


@lru_cache
def _alias_map() -> dict[str, str]:
    mapping = {s.lower(): s for s in whitelist()}
    for canonical, aliases in (profile().get("skill_aliases") or {}).items():
        for alias in aliases:
            mapping[alias.lower()] = canonical
    return mapping


def canonical(term: str) -> str | None:
    return _alias_map().get((term or "").strip().lower())


def keep_known(terms: list[str]) -> list[str]:
    """Garde uniquement les compétences réellement dans le profil (forme canonique, sans doublon)."""
    out = []
    for t in terms or []:
        c = canonical(str(t))
        if c and c not in out:
            out.append(c)
    return out


def _mentions(text: str, term: str) -> bool:
    return re.search(rf"(?<![\w.#+-]){re.escape(term)}(?![\w#+])", text, re.I) is not None


def found_in(text: str) -> list[str]:
    """Compétences de la liste blanche citées dans un texte (offre d'emploi)."""
    hits = []
    for alias, canon in _alias_map().items():
        if len(alias) > 1 and _mentions(text, alias) and canon not in hits:
            hits.append(canon)
    return hits


def invented(text: str) -> list[str]:
    """Technologies citées dans un texte généré mais absentes du profil."""
    known = {k.lower() for k in _alias_map()}
    bad = []
    for term in TECH_VOCABULARY:
        if term.lower() in known:
            continue
        # « R » et « Go » sont trop ambigus en prose : on ne les cherche qu'en liste « R, Python »
        if term in ("R", "Go"):
            if re.search(rf"(?:^|[,(/]\s*){term}(?:\s*[,)/]|$)", text):
                bad.append(term)
            continue
        if _mentions(text, term):
            bad.append(term)
    return bad


BANNED_PHRASES = [
    "passionné", "passionnée", "je suis convaincu", "n'hésitez pas", "dynamique et motivé", "synergie",
    "véritable atout", "fort de", "forte de", "au sein de votre prestigieuse", "relever de nouveaux défis",
    "je me permets", "valeur ajoutée", "I am excited", "I'm excited", "thrilled", "passionate", "leverage",
    "synergy", "I am confident that", "dynamic", "fast-paced", "—",
]


def style_problems(text: str) -> list[str]:
    low = text.lower()
    return [p for p in BANNED_PHRASES if p.lower() in low]
