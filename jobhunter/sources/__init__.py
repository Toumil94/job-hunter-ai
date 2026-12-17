"""
Sources d'offres. Uniquement des API publiques ou officielles : pas de scraping de
LinkedIn, Indeed ou jobs.ch (interdit par leurs conditions, risque de bannissement).
"""

from __future__ import annotations

import html
import os
import re
import time
from collections.abc import Callable

import requests

from ..models import Job

UA = {"User-Agent": "job-hunter-ai/2.0 (+https://github.com/Toumil94/job-hunter-ai)"}


def clean(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()


def in_area(location: str, allowed: list[str]) -> bool:
    loc = (location or "").lower()
    return not loc or any(a in loc for a in allowed)


# --- Adzuna -------------------------------------------------------------------
def adzuna(queries: list[str], locations: list[str], max_days: int) -> list[Job]:
    app_id, app_key = os.getenv("ADZUNA_APP_ID"), os.getenv("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        return []
    jobs = []
    # Une seule recherche par mot-clé, centrée sur la première ville avec un rayon de 70 km
    # (Genève → Lausanne, Nyon, Vaud) : 3 fois moins d'appels, sous les limites du niveau gratuit.
    for q in queries:
        for loc in locations[:1]:
            time.sleep(1)
            r = requests.get(
                "https://api.adzuna.com/v1/api/jobs/ch/search/1",
                params={"app_id": app_id, "app_key": app_key, "what": q, "where": loc, "distance": 70,
                        "results_per_page": 50, "max_days_old": max_days, "sort_by": "date",
                        "content-type": "application/json"},
                timeout=30, headers=UA,
            )
            if not r.ok:
                continue
            for res in r.json().get("results", []):
                smin, smax = res.get("salary_min"), res.get("salary_max")
                jobs.append(Job(
                    title=clean(res.get("title")), company=clean(res.get("company", {}).get("display_name")),
                    location=res.get("location", {}).get("display_name", ""),
                    description=clean(res.get("description")), url=res.get("redirect_url", ""),
                    posted_at=res.get("created", ""), source="adzuna",
                    salary=f"{int(smin):,}–{int(smax):,} CHF" if smin and smax else "",
                ))
    return jobs


# --- Jooble -------------------------------------------------------------------
def jooble(queries: list[str], locations: list[str], max_days: int) -> list[Job]:
    key = os.getenv("JOOBLE_API_KEY")
    if not key:
        return []
    jobs = []
    for q in queries:
        for loc in locations[:1]:
            time.sleep(1.5)
            r = requests.post(f"https://jooble.org/api/{key}",
                              json={"keywords": q, "location": loc, "radius": "70", "page": "1"},
                              timeout=30, headers=UA)
            if not r.ok:
                print(f"  ⚠️ Jooble : HTTP {r.status_code}")
                return jobs
            for res in r.json().get("jobs", []):
                jobs.append(Job(
                    title=clean(res.get("title")), company=clean(res.get("company")),
                    location=res.get("location", ""), description=clean(res.get("snippet")),
                    url=res.get("link", ""), posted_at=res.get("updated", ""), source="jooble",
                    salary=res.get("salary") or "",
                ))
    return jobs


# --- Pages carrières officielles (API publiques des ATS) ----------------------
def greenhouse(slugs: list[str]) -> list[Job]:
    jobs = []
    for slug in slugs:
        r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
                         params={"content": "true"}, timeout=30, headers=UA)
        if not r.ok:
            continue
        for res in r.json().get("jobs", []):
            jobs.append(Job(
                title=res.get("title", ""), company=slug.replace("-", " ").title(),
                location=(res.get("location") or {}).get("name", ""), description=clean(res.get("content")),
                url=res.get("absolute_url", ""), posted_at=res.get("updated_at", ""), source="greenhouse",
            ))
    return jobs


def lever(slugs: list[str]) -> list[Job]:
    jobs = []
    for slug in slugs:
        r = requests.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}, timeout=30,
                         headers=UA)
        if not r.ok:
            continue
        for res in r.json():
            jobs.append(Job(
                title=res.get("text", ""), company=slug.replace("-", " ").title(),
                location=(res.get("categories") or {}).get("location", ""),
                description=clean(res.get("descriptionPlain") or res.get("description")),
                url=res.get("hostedUrl", ""), apply_url=res.get("applyUrl", ""), source="lever",
            ))
    return jobs


def smartrecruiters(slugs: list[str]) -> list[Job]:
    jobs = []
    for slug in slugs:
        r = requests.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"limit": 100},
                         timeout=30, headers=UA)
        if not r.ok:
            continue
        for res in r.json().get("content", []):
            loc = res.get("location") or {}
            jobs.append(Job(
                title=res.get("name", ""), company=(res.get("company") or {}).get("name", slug),
                location=", ".join(x for x in (loc.get("city"), loc.get("country")) if x),
                url=f"https://jobs.smartrecruiters.com/{slug}/{res.get('id')}", posted_at=res.get("releasedDate", ""),
                source="smartrecruiters",
            ))
    return jobs


# --- V.I.E / V.I.A (Business France) -------------------------------------------
# Même accès que la page publique mon-vie-via.businessfrance.fr : la clé ci-dessous est celle que le site
# envoie pour tout visiteur, sans connexion. Les offres sont publiques ; postuler demande ton compte Business France.
VIE_API = "https://civiweb-api-prd.azurewebsites.net/api/Offers/search"
VIE_PUBLIC_KEY = os.getenv("VIE_API_KEY") or "I+KwpoLPiXIsjxNT/NQ2iOFz8+iuygxAODs9FeAEWYM="
VIE_PAGE = "https://mon-vie-via.businessfrance.fr/offres/{id}"
VIE_DATA_WORDS = re.compile(r"data|donn[ée]es|\bbi\b|business intelligence|analyst|analyste|analytics|power ?bi|ia\b|"
                            r"\bai\b|intelligence artificielle|machine learning|digital|reporting|business analyst|"
                            r"contr[ôo]le de gestion|performance|crm|it\b|informatique|automation", re.I)


def _pick(rec: dict, *keys, default=""):
    for k in keys:
        v = rec.get(k)
        if v not in (None, ""):
            return v
    return default


def vie(allowed_places: list[str], max_pages: int = 8) -> list[Job]:
    """Offres V.I.E et V.I.A en Suisse, filtrées sur les métiers data / BI / IA."""
    headers = {**UA, "X-API-KEY": VIE_PUBLIC_KEY, "Accept": "application/json",
               "Origin": "https://mon-vie-via.businessfrance.fr", "Referer": "https://mon-vie-via.businessfrance.fr/"}
    jobs = []
    for page in range(max_pages):
        body = {"limit": 100, "skip": page * 100, "query": "", "activitySectorId": [], "missionsTypeIds": [],
                "missionsDurations": [], "gerographicZones": [], "countriesIds": [], "specializationsIds": [],
                "entreprisesIds": [], "studiesLevelIds": []}
        try:
            r = requests.post(VIE_API, json=body, headers=headers, timeout=40)
        except requests.RequestException as exc:
            print(f"  ⚠️ V.I.E : {type(exc).__name__}")
            break
        if not r.ok:
            print(f"  ⚠️ V.I.E : HTTP {r.status_code}")
            break
        data = r.json()
        records = data.get("result") or data.get("results") or data.get("items") or data.get("data") or (
            data if isinstance(data, list) else [])
        if not records:
            break
        for rec in records:
            country = str(_pick(rec, "countryName", "country", "pays", "countryNameEn"))
            if not re.search(r"suisse|switzerland|schweiz", country, re.I):
                continue
            city = str(_pick(rec, "cityName", "city", "ville", "localisation"))
            if city and not in_area(city, allowed_places):
                continue
            title = clean(str(_pick(rec, "missionTitle", "title", "titre", "intitule")))
            text = clean(" ".join(str(_pick(rec, k)) for k in
                                  ("missionDescription", "description", "missionObjectives", "candidateProfile", "profil")))
            if not VIE_DATA_WORDS.search(f"{title} {text[:600]}"):
                continue
            kind = str(_pick(rec, "missionType", "contractType", default="VIE"))
            months = _pick(rec, "missionDuration", "duration", default="")
            oid = _pick(rec, "id", "offerId", "idOffre")
            jobs.append(Job(
                title=title if re.search(r"\bvi[ea]\b|v\.i\.[ea]", title, re.I) else f"V.I.E · {title}",
                company=clean(str(_pick(rec, "organizationName", "companyName", "entreprise", "company"))),
                location=f"{city}, Suisse" if city else "Suisse",
                description=(f"Volontariat international ({kind}, {months} mois). " if months else
                             f"Volontariat international ({kind}). ") + text,
                url=VIE_PAGE.format(id=oid), source="vie",
                posted_at=str(_pick(rec, "creationDate", "startBroadcastDate", "publicationDate")),
                salary=str(_pick(rec, "indemnite", "allowance", "salary")),
            ))
        if len(records) < 100:
            break
    return jobs


SOURCES: dict[str, Callable[..., list[Job]]] = {
    "adzuna": adzuna, "jooble": jooble, "vie": vie,
    "greenhouse": greenhouse, "lever": lever, "smartrecruiters": smartrecruiters,
}
