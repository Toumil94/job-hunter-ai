"""
Base de suivi des candidatures.

- Supabase (Postgres gratuit) si SUPABASE_URL et SUPABASE_SERVICE_KEY sont définis :
  c'est ce que lit le dashboard sur ton téléphone.
- Sinon SQLite local (data/jobhunter.db), pratique pour tester.

Les fichiers (CV, lettres, captures) vont dans le stockage privé Supabase ou dans data/files.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

from .config import DATA_DIR, env
from .models import Job, Status, company_key, now_iso

JOB_FIELDS = list(Job.__dataclass_fields__)
BUCKET = "documents"


class Store:
    # --- offres -------------------------------------------------------------
    def get(self, job_id: str) -> Job | None: ...
    def known_ids(self, ids: Iterable[str]) -> set[str]: ...
    def upsert(self, job: Job) -> None: ...
    def list(self, statuses: Iterable[str] | None = None, limit: int = 2000) -> list[Job]: ...
    # --- journal ------------------------------------------------------------
    def log(self, job_id: str | None, kind: str, detail: dict | None = None) -> None: ...
    def events(self, limit: int = 200) -> list[dict]: ...
    # --- réglages pilotables depuis le dashboard ----------------------------
    def get_setting(self, key: str, default: str = "") -> str: ...
    def set_setting(self, key: str, value: str) -> None: ...
    # --- fichiers -----------------------------------------------------------
    def put_file(self, path: str, data: bytes, content_type: str) -> str: ...
    def get_file(self, path: str) -> bytes: ...
    def file_url(self, path: str, expires: int = 3600) -> str: ...

    # --- helpers communs ----------------------------------------------------
    def save(self, job: Job, event: str | None = None, **detail) -> None:
        job.updated_at = now_iso()
        self.upsert(job)
        if event:
            self.log(job.id, event, detail or None)

    def set_status(self, job: Job, status: Status, **detail) -> None:
        old = job.status
        job.status = status.value
        self.save(job, "status", **{"from": old, "to": status.value, **detail})

    def applied_since(self, days: float) -> list[Job]:
        limit = datetime.now(UTC) - timedelta(days=days)
        out = []
        for job in self.list([s.value for s in (Status.APPLIED, Status.FOLLOWED_UP, Status.INTERVIEW,
                                                 Status.REJECTED, Status.OFFER, Status.GHOSTED)]):
            if job.applied_at and datetime.fromisoformat(job.applied_at) >= limit:
                out.append(job)
        return out

    def recently_applied_company(self, company: str, days: int) -> bool:
        key = company_key(company)
        return bool(key) and any(company_key(j.company) == key for j in self.applied_since(days))

    def paused(self) -> bool:
        return self.get_setting("paused", "false") == "true"


# =============================================================================
# SQLite
# =============================================================================
class SqliteStore(Store):
    def __init__(self, path: Path | None = None):
        self.path = Path(path or DATA_DIR / "jobhunter.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.files = self.path.parent / "files"
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        cols = ", ".join(f"{f} TEXT" if f != "id" else "id TEXT PRIMARY KEY" for f in JOB_FIELDS)
        self.db.executescript(f"""
            CREATE TABLE IF NOT EXISTS jobs ({cols});
            CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT,
                at TEXT, kind TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
        """)

    def _row_to_job(self, row) -> Job:
        data = dict(row)
        data["analysis"] = json.loads(data.get("analysis") or "{}")
        data["score"] = int(data["score"]) if data.get("score") not in (None, "") else None
        data["followups"] = int(data.get("followups") or 0)
        return Job.from_row(data)

    def get(self, job_id):
        row = self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def known_ids(self, ids):
        ids = list(ids)
        if not ids:
            return set()
        marks = ",".join("?" * len(ids))
        return {r[0] for r in self.db.execute(f"SELECT id FROM jobs WHERE id IN ({marks})", ids)}

    def upsert(self, job):
        row = job.to_row()
        row["analysis"] = json.dumps(row["analysis"], ensure_ascii=False)
        cols = ",".join(row)
        marks = ",".join("?" * len(row))
        updates = ",".join(f"{c}=excluded.{c}" for c in row if c != "id")
        self.db.execute(f"INSERT INTO jobs ({cols}) VALUES ({marks}) ON CONFLICT(id) DO UPDATE SET {updates}",
                        list(row.values()))
        self.db.commit()

    def list(self, statuses=None, limit=2000):
        if statuses:
            statuses = list(statuses)
            marks = ",".join("?" * len(statuses))
            rows = self.db.execute(f"SELECT * FROM jobs WHERE status IN ({marks}) "
                                   f"ORDER BY found_at DESC LIMIT ?", [*statuses, limit])
        else:
            rows = self.db.execute("SELECT * FROM jobs ORDER BY found_at DESC LIMIT ?", (limit,))
        return [self._row_to_job(r) for r in rows]

    def log(self, job_id, kind, detail=None):
        self.db.execute("INSERT INTO events (job_id, at, kind, detail) VALUES (?,?,?,?)",
                        (job_id, now_iso(), kind, json.dumps(detail or {}, ensure_ascii=False)))
        self.db.commit()

    def events(self, limit=200):
        rows = self.db.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
        return [{**dict(r), "detail": json.loads(r["detail"] or "{}")} for r in rows]

    def get_setting(self, key, default=""):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key, value):
        self.db.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, value))
        self.db.commit()

    def put_file(self, path, data, content_type):
        target = self.files / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return path

    def get_file(self, path):
        return (self.files / path).read_bytes()

    def file_url(self, path, expires=3600):
        return (self.files / path).resolve().as_uri()


# =============================================================================
# Supabase (API REST PostgREST + Storage, sans SDK)
# =============================================================================
class SupabaseStore(Store):
    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"apikey": key, "Authorization": f"Bearer {key}"})

    def _rest(self, method, table, **kw):
        r = self.s.request(method, f"{self.url}/rest/v1/{table}", timeout=30, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"Supabase {table}: {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    @staticmethod
    def _clean(row: dict) -> dict:
        # Postgres refuse "" pour les colonnes timestamptz / int : on envoie NULL
        out = {}
        for k, v in row.items():
            out[k] = None if v == "" and (k.endswith("_at") or k == "score") else v
        return out

    def get(self, job_id):
        rows = self._rest("GET", "jobs", params={"id": f"eq.{job_id}", "select": "*"})
        return Job.from_row(rows[0]) if rows else None

    def known_ids(self, ids):
        ids = list(ids)
        found = set()
        for i in range(0, len(ids), 150):
            chunk = ",".join(ids[i:i + 150])
            rows = self._rest("GET", "jobs", params={"id": f"in.({chunk})", "select": "id"})
            found |= {r["id"] for r in rows}
        return found

    def upsert(self, job):
        self._rest("POST", "jobs", json=self._clean(job.to_row()),
                   headers={"Prefer": "resolution=merge-duplicates,return=minimal"})

    def list(self, statuses=None, limit=2000):
        params = {"select": "*", "order": "found_at.desc", "limit": str(limit)}
        if statuses:
            params["status"] = f"in.({','.join(statuses)})"
        return [Job.from_row(r) for r in self._rest("GET", "jobs", params=params)]

    def log(self, job_id, kind, detail=None):
        self._rest("POST", "events", json={"job_id": job_id, "kind": kind, "detail": detail or {}},
                   headers={"Prefer": "return=minimal"})

    def events(self, limit=200):
        return self._rest("GET", "events", params={"select": "*", "order": "id.desc", "limit": str(limit)})

    def get_setting(self, key, default=""):
        rows = self._rest("GET", "settings", params={"key": f"eq.{key}", "select": "value"})
        return rows[0]["value"] if rows else default

    def set_setting(self, key, value):
        self._rest("POST", "settings", json={"key": key, "value": value},
                   headers={"Prefer": "resolution=merge-duplicates,return=minimal"})

    def put_file(self, path, data, content_type):
        r = self.s.post(f"{self.url}/storage/v1/object/{BUCKET}/{path}", data=data, timeout=60,
                        headers={"Content-Type": content_type, "x-upsert": "true"})
        if r.status_code >= 400:
            raise RuntimeError(f"Supabase storage: {r.status_code} {r.text[:200]}")
        return path

    def get_file(self, path):
        r = self.s.get(f"{self.url}/storage/v1/object/{BUCKET}/{path}", timeout=60)
        r.raise_for_status()
        return r.content

    def file_url(self, path, expires=3600):
        r = self.s.post(f"{self.url}/storage/v1/object/sign/{BUCKET}/{path}", json={"expiresIn": expires},
                        timeout=30)
        r.raise_for_status()
        return f"{self.url}/storage/v1{r.json()['signedURL']}"


_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        url, key = env("SUPABASE_URL"), env("SUPABASE_SERVICE_KEY")
        _store = SupabaseStore(url, key) if url and key else SqliteStore()
    return _store
