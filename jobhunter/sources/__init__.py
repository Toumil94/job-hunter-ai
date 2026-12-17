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


SOURCES: dict[str, Callable[..., list[Job]]] = {
    "adzuna": adzuna, "jooble": jooble,
    "greenhouse": greenhouse, "lever": lever, "smartrecruiters": smartrecruiters,
}
