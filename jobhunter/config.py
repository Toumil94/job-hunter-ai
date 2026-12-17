"""Chargement des réglages, du profil maître et des secrets."""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("JOBHUNTER_DATA_DIR", ROOT / "data"))


def env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


@lru_cache
def settings() -> dict:
    data = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text(encoding="utf-8"))
    mode = env("APPLY_MODE")
    if mode in ("dry_run", "live"):
        data["apply"]["mode"] = mode
    return data


@lru_cache
def profile() -> dict:
    return yaml.safe_load((ROOT / "config" / "profile.yaml").read_text(encoding="utf-8"))


def _contact(key: str, default: str = "") -> str:
    return env(f"CANDIDATE_{key.upper()}") or str((profile().get("contact") or {}).get(key, "") or default)


@dataclass
class Contact:
    """Coordonnées : secrets CANDIDATE_* en priorité, sinon la section contact du profil."""

    email: str = field(default_factory=lambda: _contact("email") or env("EMAIL_SENDER"))
    phone: str = field(default_factory=lambda: _contact("phone"))
    address: str = field(default_factory=lambda: _contact("address"))
    postal_code: str = field(default_factory=lambda: _contact("postal_code"))
    city: str = field(default_factory=lambda: _contact("city", "Genève"))
    birth_date: str = field(default_factory=lambda: _contact("birth_date"))

    @property
    def photo_data_uri(self) -> str:
        return _photo()


@lru_cache
def _photo() -> str:
    """Photo : secret CANDIDATE_PHOTO_B64, fichier private/photo.jpg, ou la photo publique du portfolio."""
    raw = env("CANDIDATE_PHOTO_B64")
    if raw:
        return f"data:image/jpeg;base64,{raw}"
    local = ROOT / "private" / "photo.jpg"
    if local.exists():
        return "data:image/jpeg;base64," + base64.b64encode(local.read_bytes()).decode()
    url = _contact("photo_url")
    if url and not env("JOBHUNTER_NO_NETWORK"):
        try:
            import requests

            r = requests.get(url, timeout=15)
            if r.ok and r.headers.get("content-type", "").startswith("image"):
                return f"data:{r.headers['content-type']};base64," + base64.b64encode(r.content).decode()
        except Exception:
            pass
    return ""


def full_name() -> str:
    ident = profile()["identity"]
    return f"{ident['first_name']} {ident['last_name']}"
