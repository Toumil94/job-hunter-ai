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

from . import export, llm, mail, notify
from .agents import analyst, applier, followup, scout, tracker, writer
from .config import env, settings
from .store import SupabaseStore, get_store


def check() -> int:
    rows = [
        ("IA gratuite (Groq / Gemini)", llm.available()),
        ("Offres Adzuna", bool(env("ADZUNA_APP_ID") and env("ADZUNA_APP_KEY"))),
        ("Offres Jooble", bool(env("JOOBLE_API_KEY"))),
        ("Base Supabase (facultatif)", isinstance(get_store(), SupabaseStore)),
        ("Gmail (envoi + lecture)", mail.configured()),
        ("Notifications par e-mail", mail.configured()),
        ("Lien du dashboard chiffré", bool(export.key())),
        ("Mot de passe comptes candidats (ATS_PASSWORD)", bool(env("ATS_PASSWORD"))),
    ]
    for name, ok in rows:
        print(f"{'✅' if ok else '⚪'} {name}")
    print(f"Mode d'envoi : {settings()['apply']['mode']}")
    return 0 if rows[0][1] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobhunter", description="Équipe d'agents de candidature")
    parser.add_argument("command", choices=["auto", "run", "scout", "analyze", "digest", "write", "apply", "inbox",
                                            "followup", "export", "check", "alert"])
    parser.add_argument("--id", help="identifiant d'une offre")
    parser.add_argument("--out", default=env("EXPORT_DIR"), help="dossier d'export pour les pages du portfolio")
    args = parser.parse_args(argv)

    if args.command == "check":
        return check()
    if args.command == "alert":
        notify.email("⚠️ Les agents ont rencontré une erreur",
                     "Le passage des agents s'est arrêté sur une erreur technique.\n"
                     f"<a href=\"{env('RUN_URL')}\">Voir le détail sur GitHub</a>\n\n"
                     "Rien n'a été envoyé de travers : le prochain passage reprendra là où celui-ci s'est arrêté.")
        return 0
    store = get_store()
    if args.command == "auto":
        # GitHub peut retarder ou sauter un créneau : chaque passage planifié vérifie si le cycle
        # du jour a déjà eu lieu. Sinon (et s'il est au moins 6 h à Genève), il le fait lui-même.
        from datetime import datetime
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo("Europe/Zurich"))
        done_today = store.get_setting("last_daily_run", "") == now.date().isoformat()
        args.command = "run" if (not done_today and 6 <= now.hour < 21) else "inbox"
        print(f"🕰️ {now:%H:%M} à Genève : {'cycle du jour' if args.command == 'run' else 'lecture de la boîte mail'}")
    try:
        if args.command in ("run", "scout"):
            if store.paused():
                print("⏸️ Agents en pause depuis le dashboard")
                return 0
            tracker.housekeeping(store)
            if args.command == "run":
                tracker.refresh_documents(store)
            new = scout.run(store)
            if args.command == "run":
                analyst.run(store, new)
                analyst.run(store)  # reliquat des passages précédents (quota)
                applier.run(store)
                followup.inbox(store)
                followup.followups(store)
                followup.stale_needs_you(store)
                tracker.digest(store)
                from datetime import datetime
                from zoneinfo import ZoneInfo

                store.set_setting("last_daily_run", datetime.now(ZoneInfo("Europe/Zurich")).date().isoformat())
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
            applier.run(store, approved_only=True)   # tes feux verts partent sans attendre le lendemain
        elif args.command == "followup":
            followup.followups(store)
        if args.out and args.command != "check":
            export.write(store, args.out)
        if args.command in ("run", "inbox") and mail.configured():
            try:
                mail.tidy_inbox()
            except Exception as exc:
                print(f"  ⚠️ rangement de la boîte : {exc}")
    finally:
        if args.command in ("run", "digest"):
            notify.flush("Point du jour")
        else:
            notify.stash(store)
    return 0


if __name__ == "__main__":
    sys.exit(main())
