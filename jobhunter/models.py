"""Modèle de données partagé par tous les agents."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import Enum


class Status(str, Enum):
    NEW = "new"                    # trouvée par le Scout
    OFF_TARGET = "off_target"      # écartée par l'Analyste
    TO_APPLY = "to_apply"          # retenue, en attente du Rédacteur / Postulant
    READY = "ready"                # CV + lettre prêts (mode dry_run : on s'arrête là)
    NEEDS_YOU = "needs_you"        # le Postulant est bloqué (CAPTCHA, compte, champ inconnu)
    APPLIED = "applied"            # candidature envoyée
    FOLLOWED_UP = "followed_up"    # relance envoyée
    INTERVIEW = "interview"
    OFFER = "offer"
    REJECTED = "rejected"          # refus reçu
    GHOSTED = "ghosted"            # aucune réponse après N jours
    SKIPPED = "skipped"            # écartée à la main depuis le dashboard
    FAILED = "failed"              # erreur technique

    @classmethod
    def active_applications(cls) -> set[Status]:
        return {cls.APPLIED, cls.FOLLOWED_UP}


STATUS_LABELS_FR = {
    Status.NEW: "Nouvelle",
    Status.OFF_TARGET: "Hors cible",
    Status.TO_APPLY: "À postuler",
    Status.READY: "Dossier prêt",
    Status.NEEDS_YOU: "À finir par toi",
    Status.APPLIED: "Postulé",
    Status.FOLLOWED_UP: "Relancé",
    Status.INTERVIEW: "Entretien",
    Status.OFFER: "Offre",
    Status.REJECTED: "Refus",
    Status.GHOSTED: "Sans réponse",
    Status.SKIPPED: "Écartée",
    Status.FAILED: "Erreur",
}


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _norm(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9àâäéèêëïîôùûüÿçœæ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def company_key(company: str) -> str:
    """Clé stable d'entreprise : « UBP SA » et « Union Bancaire Privée, UBP SA » restent distincts,
    mais « Pictet & Cie (Europe) SA » et « Pictet & Cie » se rejoignent."""
    key = _norm(re.sub(r"\(.*?\)", " ", company or ""))
    key = re.sub(r"\b(sa|ag|sàrl|sarl|gmbh|ltd|inc|group|groupe|suisse|switzerland|schweiz)\b", "", key)
    return re.sub(r"\s+", " ", key).strip()


@dataclass
class Job:
    title: str
    company: str
    location: str = ""
    url: str = ""
    description: str = ""
    source: str = ""
    posted_at: str = ""
    salary: str = ""
    id: str = ""
    found_at: str = field(default_factory=now_iso)
    language: str = ""              # fr | en | de
    score: int | None = None
    analysis: dict = field(default_factory=dict)
    status: str = Status.NEW.value
    apply_url: str = ""
    ats: str = ""
    contact_email: str = ""
    cv_path: str = ""
    letter_path: str = ""
    letter_text: str = ""
    applied_at: str = ""
    last_contact_at: str = ""
    followups: int = 0
    next_action_at: str = ""
    notes: str = ""
    updated_at: str = field(default_factory=now_iso)

    def __post_init__(self):
        if not self.id:
            raw = f"{_norm(self.title)}|{company_key(self.company)}"
            self.id = hashlib.sha1(raw.encode()).hexdigest()[:12]

    def to_row(self) -> dict:
        return asdict(self)

    @classmethod
    def from_row(cls, row: dict) -> Job:
        allowed = cls.__dataclass_fields__
        data = {k: v for k, v in row.items() if k in allowed}
        for key in ("analysis",):
            if data.get(key) is None:
                data[key] = {}
        for key, f in allowed.items():
            if key in data and data[key] is None and f.type == "str":
                data[key] = ""
        return cls(**data)

    @property
    def label(self) -> str:
        return f"{self.title} · {self.company}"
