"""
Chef d'orchestre de l'équipe d'agents.

    python -m jobhunter run            # cycle quotidien complet
    python -m jobhunter scout          # 1 · récupérer les offres
    python -m jobhunter analyze        # 2 · noter les offres
    python -m jobhunter digest         # 3 · récapitulatif du jour (Tracker)
    python -m jobhunter write --id ID  # 4 · CV + lettre pour une offre
    python -m jobhunter apply [--id ID]# 5 · postuler
    python -m jobhunter inbox          # 6 · lire les réponses dans Gmail
    python -m jobhunter followup       # 6 · relances
    python -m jobhunter check          # vérifier la configuration
"""

from __future__ import annotations

import argparse
import sys

from . import llm, mail, notify
from .agents import analyst, applier, followup, scout, tracker, writer
from .config import env, settings
from .store import SupabaseStore, get_store


def check() -> int:
    rows = [
        ("IA gratuite (Groq / Gemini)", llm.available()),
        ("Offres Adzuna", bool(env("ADZUNA_APP_ID") and env("ADZUNA_APP_KEY"))),
        ("Offres Jooble", bool(env("JOOBLE_API_KEY"))),
        ("Base Supabase (dashboard)", isinstance(get_store(), SupabaseStore)),
        ("Gmail (envoi + lecture)", mail.configured()),
        ("Telegram (notifications)", bool(env("TELEGRAM_BOT_TOKEN") and env("TELEGRAM_CHAT_ID"))),
        ("Coordonnées privées (CANDIDATE_PHONE…)", bool(env("CANDIDATE_PHONE"))),
        ("Photo du CV (CANDIDATE_PHOTO_B64)", bool(env("CANDIDATE_PHOTO_B64"))),
        ("Mot de passe comptes candidats (ATS_PASSWORD)", bool(env("ATS_PASSWORD"))),
    ]
    for name, ok in rows:
        print(f"{'✅' if ok else '⚪'} {name}")
    print(f"Mode d'envoi : {settings()['apply']['mode']}")
    return 0 if rows[0][1] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobhunter", description="Équipe d'agents de candidature")
    parser.add_argument("command", choices=["run", "scout", "analyze", "digest", "write", "apply", "inbox",
                                            "followup", "check"])
    parser.add_argument("--id", help="identifiant d'une offre")
    args = parser.parse_args(argv)

    if args.command == "check":
        return check()
    store = get_store()
    try:
        if args.command in ("run", "scout"):
            if store.paused():
                print("⏸️ Agents en pause depuis le dashboard")
                return 0
            new = scout.run(store)
            if args.command == "run":
                analyst.run(store, new)
                analyst.run(store)  # reliquat des passages précédents (quota)
                applier.run(store)
                followup.inbox(store)
                followup.followups(store)
                followup.stale_needs_you(store)
                tracker.digest(store)
        elif args.command == "analyze":
            analyst.run(store)
        elif args.command == "digest":
            print(tracker.digest(store))
        elif args.command == "write":
            job = store.get(args.id)
            if not job:
                print("Offre introuvable")
                return 1
            writer.write(job, store)
            print(job.cv_path, job.letter_path, sep="\n")
        elif args.command == "apply":
            applier.run(store, args.id)
        elif args.command == "inbox":
            followup.inbox(store, hours=6)
        elif args.command == "followup":
            followup.followups(store)
    finally:
        notify.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
