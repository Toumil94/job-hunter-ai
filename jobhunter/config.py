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


@dataclass
class Contact:
    """Coordonnées privées : uniquement depuis l'environnement (secrets)."""

    email: str = field(default_factory=lambda: env("CANDIDATE_EMAIL") or env("EMAIL_SENDER"))
    phone: str = field(default_factory=lambda: env("CANDIDATE_PHONE"))
    address: str = field(default_factory=lambda: env("CANDIDATE_ADDRESS"))
    postal_code: str = field(default_factory=lambda: env("CANDIDATE_POSTAL_CODE"))
    city: str = field(default_factory=lambda: env("CANDIDATE_CITY", "Genève"))
    birth_date: str = field(default_factory=lambda: env("CANDIDATE_BIRTH_DATE"))

    @property
    def photo_data_uri(self) -> str:
        """Photo en base64 (secret CANDIDATE_PHOTO_B64) ou fichier local private/photo.jpg."""
        raw = env("CANDIDATE_PHOTO_B64")
        if raw:
            return f"data:image/jpeg;base64,{raw}"
        local = ROOT / "private" / "photo.jpg"
        if local.exists():
            return "data:image/jpeg;base64," + base64.b64encode(local.read_bytes()).decode()
        return ""


def full_name() -> str:
    ident = profile()["identity"]
    return f"{ident['first_name']} {ident['last_name']}"
