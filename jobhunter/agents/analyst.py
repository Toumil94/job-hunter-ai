"""
Agent 2 · Analyste : évalue chaque offre trouvée par le Scout.

1. Filtre sans IA (séniorité, allemand exigé…) pour économiser le quota gratuit.
2. Note sur 100 par le LLM, avec les compétences qui collent et celles qui manquent.
3. Décide : à postuler, à regarder, ou hors cible.
"""

from __future__ import annotations

import re

from .. import llm
from ..config import profile, settings
from ..models import Job, Status
from ..store import Store
from . import skills

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
STOP = {
    "fr": {"le", "la", "les", "des", "et", "vous", "nous", "pour", "avec", "une", "dans", "votre", "est"},
    "en": {"the", "and", "you", "we", "for", "with", "our", "your", "is", "are", "will", "of", "to"},
    "de": {"und", "die", "der", "das", "sie", "wir", "mit", "für", "ihre", "eine", "ist", "von", "zu"},
}


def detect_language(text: str) -> str:
    words = re.findall(r"[a-zäöüéèàç]+", (text or "").lower())
    scores = {lang: sum(w in stop for w in words) for lang, stop in STOP.items()}
    return max(scores, key=scores.get) if any(scores.values()) else "fr"


def _has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", text) is not None


INTERNSHIP = re.compile(r"\b(stage|stagiaire|intern|internship|praktikum|praktikant\w*|alternance|apprentissage)\b",
                        re.I)
CONVERSION = re.compile(
    r"pr[ée]-?embauche|possibilit[ée] d.embauche|perspectives? d.embauche|embauche (à|a) l.issue|en vue d.une? "
    r"(embauche|cdi)|d[ée]bouch\w* sur un (cdi|poste|contrat)|cdi (à|a) l.issue|suivi d.un cdi|transformable|conversion "
    r"(en|to)|permanent (position|role|contract|employment)|lead to (a )?(full.time|permanent)|full.time offer|return offer|"
    r"graduate (program|programme|scheme)|trainee.?(program|programme)|festanstellung|übernahme|"
    r"(chance|opportunit\w*|possibility) (of|for|to) (being )?(hired|join\w* permanently|a permanent)", re.I)


def is_internship(job: Job) -> bool:
    return bool(INTERNSHIP.search(job.title))


def internship_without_future(job: Job) -> bool:
    """Un stage n'est retenu que s'il peut déboucher sur un vrai contrat."""
    if not is_internship(job):
        return False
    if CONVERSION.search(f"{job.title} {job.description}"):
        return False
    return job.analysis.get("conversion_chance") not in ("high", "possible")


def prefilter(job: Job) -> str | None:
    """Renvoie la raison du rejet, ou None si l'offre passe."""
    cfg = settings()["analysis"]
    from ..sources import DATA_TITLE

    if not DATA_TITLE.search(job.title):
        return "intitulé hors data, BI ou IA"
    title = job.title.lower()
    for word in cfg["exclude_title_words"]:
        if _has_word(title, word.lower()):
            return f"titre : « {word} »"
    text = f"{job.title} {job.description}".lower()
    for word in cfg["exclude_text_words"]:
        if word.lower() in text:
            return f"exigence : « {word} »"
    if detect_language(job.description or job.title) == "de" and len(job.description) > 200:
        return "offre en allemand"
    blacklist = [b.lower() for b in settings()["apply"]["blacklist_companies"]]
    if any(b and b in job.company.lower() for b in blacklist):
        return "entreprise exclue"
    return None


def candidate_summary() -> str:
    p = profile()
    lines = [f"Titre : {p['identity']['headline']['fr']}", f"Résumé : {p['summary']['fr']}",
             "Statut : permis B à Genève, disponible tout de suite, ~3 ans d'alternance data (junior).",
             "Expériences clés :"]
    for exp in p["experience"]:
        if exp.get("core"):
            lines += [f"- {b['fr']}" for b in exp["bullets"]]
    lines.append("Projets : " + "; ".join(pr["fr"] for pr in p["projects"]))
    lines.append("Compétences : " + ", ".join(skills.whitelist()))
    lines.append("Langues : " + ", ".join(p["languages"]["fr"]))
    return "\n".join(lines)


SYSTEM = """Tu es un recruteur tech exigeant en Suisse romande. Tu évalues honnêtement l'adéquation
entre un candidat junior et une offre. Tu ne gonfles pas les scores : un poste qui demande 5 ans
d'expérience ou une techno centrale que le candidat n'a pas ne dépasse pas 55."""

PROMPT = """## Candidat
{candidate}

## Offre
Titre : {title}
Entreprise : {company}
Lieu : {location}
Description : {description}

Renvoie ce JSON :
{{
  "score": <entier 0-100>,
  "role_family": "bi" | "data_analyst" | "data_engineer" | "ai_ml" | "business_analyst" | "other",
  "seniority": "junior" | "mid" | "senior" | "unknown",
  "matched_skills": [compétences du candidat demandées par l'offre],
  "missing_skills": [compétences demandées que le candidat n'a pas],
  "ats_keywords": [10 mots-clés exacts de l'offre qu'un ATS va chercher],
  "red_flags": [ex. "5 ans requis", "allemand courant exigé", "stage non rémunéré"],
  "why": "2 phrases factuelles",
  "angle": "l'expérience du candidat à mettre en avant pour cette offre, en 1 phrase",
  "offer_language": "fr" | "en" | "de" (langue dans laquelle l'annonce est rédigée),
  "internship": true | false,
  "conversion_chance": "high" | "possible" | "none" | "n/a"
}}
conversion_chance : pour un stage, l'annonce laisse-t-elle entrevoir une embauche ensuite (pré-embauche,
graduate program, « possibilité de CDI »…) ? "n/a" si ce n'est pas un stage.
Barème : 85+ quasi parfait, 75-84 bon (postuler), 60-74 partiel, <60 hors cible.
Un V.I.E / V.I.A (volontariat international de Business France) n'est pas un stage : c'est un vrai contrat de
6 à 24 mois, pensé pour les jeunes diplômés français. Le candidat y est éligible : note-le comme un poste junior."""


def analyze(job: Job) -> Job:
    reason = prefilter(job)
    job.language = detect_language(f"{job.title} {job.description}")
    if reason:
        job.score = 0
        job.analysis = {"why": f"Écartée avant l'IA ({reason})", "prefilter": reason}
        job.status = Status.OFF_TARGET.value
        return job

    result = llm.complete_json(
        PROMPT.format(candidate=candidate_summary(), title=job.title, company=job.company,
                      location=job.location, description=job.description[:3500]),
        system=SYSTEM, max_tokens=900,
    )
    job.score = max(0, min(100, int(result.get("score", 0))))
    if result.get("offer_language") in ("fr", "en", "de"):
        job.language = result["offer_language"]
    result["matched_skills"] = skills.keep_known(result.get("matched_skills", []))
    job.analysis = result

    found = [e for e in EMAIL_RE.findall(job.description) if not re.search(r"no-?reply|example", e, re.I)]
    if found and not job.contact_email:
        job.contact_email = found[0].rstrip(".")

    cfg = settings()["analysis"]
    if internship_without_future(job):
        job.analysis["prefilter"] = "stage sans perspective d'embauche"
        job.analysis["why"] = "Stage sans perspective d'embauche annoncée. " + job.analysis.get("why", "")
        job.status = Status.OFF_TARGET.value
        return job
    if job.score >= cfg["min_score_to_apply"]:
        job.status = Status.TO_APPLY.value
    elif job.score < cfg["min_score_to_keep"]:
        job.status = Status.OFF_TARGET.value
    else:
        job.status = Status.NEW.value  # visible dans le dashboard, à décider à la main
    return job


def run(store: Store, jobs: list[Job] | None = None) -> list[Job]:
    cfg = settings()["analysis"]
    if jobs is None:
        jobs = [j for j in store.list([Status.NEW.value]) if j.score is None]
    jobs = jobs[: cfg["max_offers_scored_per_run"]]
    done = []
    for job in jobs:
        try:
            analyze(job)
        except llm.LLMError as exc:
            print(f"  ⏸️ Quota IA atteint, reprise au prochain passage ({exc})")
            break
        except Exception as exc:
            print(f"  ⚠️ {job.label} : {exc}")
            continue
        store.save(job, "analyzed", score=job.score, status=job.status)
        done.append(job)
    keep = sum(j.status == Status.TO_APPLY.value for j in done)
    print(f"🧠 Analyste : {len(done)} offres notées, {keep} retenues pour candidature")
    return done
