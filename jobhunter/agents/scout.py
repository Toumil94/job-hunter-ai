"""Agent 1 · Scout : récupère chaque jour les nouvelles offres pertinentes."""

from __future__ import annotations

from ..config import settings
from ..models import Job
from ..sources import DATA_TITLE, SOURCES, in_area, vie_enrich, vie_links_from_alerts
from ..store import Store


def run(store: Store) -> list[Job]:
    cfg = settings()["search"]
    found: list[Job] = []
    counts = {}
    for name in ("adzuna", "jooble"):
        try:
            jobs = SOURCES[name](cfg["queries"], cfg["locations"], cfg["max_days_old"])
        except Exception as exc:
            print(f"  ⚠️ {name} : {exc}")
            jobs = []
        counts[name] = len(jobs)
        found += jobs
    if cfg.get("include_vie", True):
        try:
            links = vie_links_from_alerts()
            jobs = vie_enrich(links, cfg["allowed_places"])
        except Exception as exc:
            print(f"  ⚠️ vie : {type(exc).__name__}")
            jobs = []
        counts["vie"] = len(jobs)
        found += jobs
    import json

    boards = {k: list(v or []) for k, v in (cfg.get("company_boards") or {}).items()}
    try:
        learned = json.loads(store.get_setting("learned_boards", "{}") or "{}")
    except ValueError:
        learned = {}
    for kind, slugs in learned.items():
        boards[kind] = sorted(set(boards.get(kind, [])) | set(slugs))
    for name, slugs in boards.items():
        if slugs:
            try:
                jobs = SOURCES[name](slugs)
            except Exception as exc:
                print(f"  ⚠️ {name} : {exc}")
                jobs = []
            jobs = [j for j in jobs if DATA_TITLE.search(j.title)]   # seulement les postes data / BI / IA
            counts[name] = len(jobs)
            found += jobs

    # Zone géographique + dédoublonnage (même titre + même entreprise = même offre)
    unique: dict[str, Job] = {}
    for job in found:
        if not job.title or not in_area(job.location, cfg["allowed_places"]):
            continue
        current = unique.get(job.id)
        if current is None or len(job.description) > len(current.description):
            unique[job.id] = job

    known = store.known_ids(unique)
    new = [j for j in unique.values() if j.id not in known]
    for job in new:
        store.save(job, "found", source=job.source)
    print(f"🔎 Scout : {sum(counts.values())} offres brutes {counts}, {len(unique)} uniques, {len(new)} nouvelles")
    return new
