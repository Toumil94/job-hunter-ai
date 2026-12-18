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
# Pas d'accès direct à leur base : les offres arrivent par les alertes e-mail que tu crées sur
# mon-vie-via.businessfrance.fr (recherche « Suisse » + métiers data / informatique). Le Scout lit ces
# e-mails dans ta boîte Gmail, puis ouvre chaque offre publique comme le ferait un visiteur.
VIE_LINK = re.compile(r"(?:([^\n()]{4,140}?)\s*\()?(https?://mon-vie-via\.businessfrance\.fr/[^\s)\"'<>]*offres/(\d+)[^\s)\"'<>]*)",
                      re.I)
VIE_DATA_WORDS = re.compile(r"data|donn[ée]es|\bbi\b|business intelligence|analyst|analyste|analytics|power ?bi|\bia\b|"
                            r"\bai\b|intelligence artificielle|machine learning|digital|reporting|contr[ôo]le de gestion|"
                            r"performance|crm|\bit\b|informatique|automation|d[ée]veloppeur|developer|engineer|ing[ée]nieur",
                            re.I)


def vie_links_from_alerts(hours: float = 30) -> list[tuple[str, str]]:
    """(titre provisoire, lien) des offres V.I.E reçues par alerte e-mail Business France."""
    from .. import mail

    if not mail.configured():
        return []
    links: dict[str, tuple[str, str]] = {}
    for m in mail.fetch_recent(hours=hours, limit=80):
        if not re.search(r"businessfrance|civiweb|volontariat", f"{m.sender_domain} {m.subject}", re.I):
            continue
        for title, _url, oid in VIE_LINK.findall(m.text):
            links.setdefault(oid, (clean(title or ""), f"https://mon-vie-via.businessfrance.fr/offres/{oid}"))
    return list(links.values())


def vie_enrich(links: list[tuple[str, str]], allowed_places: list[str], limit: int = 12) -> list[Job]:
    """Ouvre chaque offre publique pour lire le poste, l'entreprise et le pays."""
    if not links:
        return []
    from playwright.sync_api import sync_playwright

    from ..agents.writer import _launch_args

    jobs = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**_launch_args())
        page = browser.new_page(locale="fr-FR")
        for title, url in links[:limit]:
            try:
                page.goto(url, wait_until="networkidle", timeout=45000)
                page.wait_for_timeout(2000)
                text = re.sub(r"\s+", " ", page.inner_text("body"))
                h1 = page.locator("h1").first.inner_text(timeout=3000) if page.locator("h1").count() else title
            except Exception:
                continue
            if not re.search(r"suisse|switzerland|schweiz", text, re.I):
                continue
            title = clean(h1 or title) or "Offre V.I.E"
            if not VIE_DATA_WORDS.search(f"{title} {text[:1500]}"):
                continue
            company = ""
            m = re.search(r"(?:Entreprise|Établissement|Company|Organisme)\s*:?\s*([A-Z0-9][^\n|•·]{2,60}?)\s{2,}", text)
            if m:
                company = clean(m.group(1))
            city = next((p for p in ("Genève", "Geneva", "Lausanne", "Nyon", "Zurich", "Bâle", "Basel", "Berne", "Lugano")
                         if p.lower() in text.lower()), "")
            if city and not in_area(city, allowed_places):
                continue
            jobs.append(Job(title=title if re.search(r"\bvi[ea]\b|v\.i\.[ea]", title, re.I) else f"V.I.E · {title}",
                            company=company or f"V.I.E n°{url.rsplit('/', 1)[-1]}",
                            location=f"{city}, Suisse" if city else "Suisse",
                            description=("Volontariat international en entreprise (V.I.E). " + text)[:9000],
                            url=url, source="vie"))
        browser.close()
    return jobs


# --- Pages carrières apprises -----------------------------------------------------
BOARD_URL = {
    "greenhouse": re.compile(r"(?:job-)?boards(?:-api)?\.greenhouse\.io/(?:embed/job_app\?for=)?([a-z0-9_-]+)", re.I),
    "lever": re.compile(r"jobs\.lever\.co/([a-z0-9_-]+)", re.I),
    "smartrecruiters": re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]+)", re.I),
}
DATA_TITLE = re.compile(r"data|donn[ée]es|\bbi\b|business intelligence|analyst|analyste|analytics|power ?bi|"
                        r"reporting|machine learning|\bml\b|\bai\b|\bia\b|intelligence artificielle|llm|genai|"
                        r"d[ée]cisionnel|databricks|\bsql\b|\betl\b|dashboard|tableaux? de bord|statisti|qlik|"
                        r"business analysis|bi developer|analytique|science des donn", re.I)


def board_from_url(url: str) -> tuple[str, str] | None:
    """Reconnaît la page carrières officielle derrière une offre (ex. boards.greenhouse.io/<entreprise>)."""
    for kind, pattern in BOARD_URL.items():
        m = pattern.search(url or "")
        if m and m.group(1).lower() not in ("embed", "jobs", "v1"):
            return kind, m.group(1)
    return None


SOURCES: dict[str, Callable[..., list[Job]]] = {
    "adzuna": adzuna, "jooble": jooble,
    "greenhouse": greenhouse, "lever": lever, "smartrecruiters": smartrecruiters,
}
