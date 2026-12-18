"""
Agent 5 · Postulant : ouvre l'offre, trouve le vrai formulaire, le remplit et envoie.

Chemins possibles pour chaque offre retenue :
- candidature par e-mail (adresse trouvée dans l'annonce) : envoi direct depuis ton Gmail ;
- formulaire web (Greenhouse, Lever, SmartRecruiters, sites d'entreprise…) : remplissage automatique,
  CV et lettre joints, code de vérification lu dans ta boîte mail si le site en envoie un ;
- sinon (CAPTCHA visible, LinkedIn, question sans réponse honnête…) : statut « À finir par toi »,
  et tu reçois sur Telegram le lien, la capture, le CV et la lettre pour finir en 2 minutes sur ton téléphone.

Mode dry_run : tout est fait SAUF le clic final d'envoi. Tu vois la capture du formulaire rempli.
"""

from __future__ import annotations

import re
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from ... import llm, mail
from ...config import settings
from ...models import Job, Status, now_iso
from ...store import Store
from .. import writer
from . import detect, form

MAX_STEPS = 8


class Blocked(Exception):
    """Le Postulant ne peut pas finir seul."""


# ----------------------------------------------------------------------------- garde-fous
def guard(job: Job, store: Store) -> str | None:
    cfg = settings()["apply"]
    if store.paused():
        return "agents en pause (dashboard)"
    if len(store.applied_since(1)) >= cfg["max_per_day"]:
        return f"quota du jour atteint ({cfg['max_per_day']})"
    if store.recently_applied_company(job.company, cfg["company_cooldown_days"]):
        return f"déjà postulé chez {job.company} il y a moins de {cfg['company_cooldown_days']} jours"
    if any(b.lower() in job.company.lower() for b in cfg["blacklist_companies"] if b):
        return "entreprise exclue"
    return None


def live(job: Job | None = None) -> bool:
    """Envoi réel si le mode global est « live », ou si tu as donné ton feu vert pour cette offre."""
    return settings()["apply"]["mode"] == "live" or bool(job and job.analysis.get("approved"))


# ----------------------------------------------------------------------------- e-mail
def apply_by_email(job: Job, store: Store) -> None:
    subject = job.analysis.get("letter_subject") or f"Candidature : {job.title}"
    body = job.analysis.get("email_body") or job.letter_text
    attachments = [(Path(job.cv_path).name, store.get_file(job.cv_path), "application/pdf"),
                   (Path(job.letter_path).name, store.get_file(job.letter_path), "application/pdf")]
    if not live(job):
        store.set_status(job, Status.READY, route="email", to=job.contact_email, dry_run=True)
        return
    msgid = mail.send(job.contact_email, subject, body, attachments)
    job.applied_at = job.last_contact_at = now_iso()
    job.ats = "email"
    job.analysis = {**job.analysis, "message_id": msgid}
    store.set_status(job, Status.APPLIED, route="email", to=job.contact_email)


# ----------------------------------------------------------------------------- navigateur
THIRD_PARTY = re.compile(r"linkedin|indeed|xing|google|facebook|apple", re.I)


def _click_apply(page):
    """Sur un agrégateur ou une page d'annonce : clique sur « Postuler » (gère les nouveaux onglets).
    Renvoie la page obtenue, ou None si aucun bouton n'a été trouvé."""
    for word in detect.APPLY_WORDS:
        loc = page.get_by_role("link", name=re.compile(word, re.I)).or_(
            page.get_by_role("button", name=re.compile(word, re.I))).filter(has_not_text=THIRD_PARTY).first
        try:
            if loc.count() and loc.is_visible():
                with page.context.expect_page(timeout=6000) as new:
                    loc.click(timeout=5000)
                newpage = new.value
                newpage.wait_for_load_state("domcontentloaded", timeout=20000)
                page.close()
                return newpage
        except Exception:
            try:
                page.wait_for_load_state("domcontentloaded", timeout=15000)
                return page
            except Exception:
                continue
    return None


COOKIE_REJECT = re.compile(r"tout refuser|refuser|reject all|reject|decline|only necessary|necessary only|nécessaires "
                           r"uniquement|nur notwendige|alle ablehnen|ablehnen|continuer sans accepter|continue without", re.I)
COOKIE_ACCEPT = re.compile(r"accept all|accepter|tout accepter|j'accepte|alle akzeptieren|akzeptieren|i agree|ok, compris|got it",
                           re.I)


def dismiss_cookies(page) -> None:
    """Ferme la bannière de cookies, en refusant les cookies facultatifs quand c'est possible."""
    for pattern in (COOKIE_REJECT, COOKIE_ACCEPT):
        for fr in page.frames:
            try:
                for b in form.buttons(fr):
                    if b.get("cookie") and pattern.search(b["text"]):
                        safe_click(fr.locator(f'[data-jh-btn="{b["i"]}"]'))
                        page.wait_for_timeout(800)
                        return
            except Exception:
                continue


def safe_click(loc, timeout: int = 6000) -> None:
    """Clic normal, puis forcé, puis en JavaScript (éléments recouverts ou animés)."""
    try:
        loc.click(timeout=timeout)
    except Exception:
        try:
            loc.click(timeout=3000, force=True)
        except Exception:
            loc.evaluate("el => el.click()")


def resolve(page, job: Job):
    """Suit les redirections jusqu'au vrai formulaire (max 4 sauts)."""
    page.goto(job.apply_url or job.url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(2500)
    for _ in range(4):
        dismiss_cookies(page)
        hint = detect.bot_check(page)
        if hint:
            raise Blocked(hint)
        ats = detect.ats_from_url(page.url)
        if ats in detect.NEVER_AUTOMATE:
            raise Blocked(f"candidature via {ats} : à faire toi-même pour protéger ton compte")
        fields = [f for f in form.extract(form.best_frame(page)) if f["kind"] not in ("checkbox",)]
        has_form = any(f["kind"] == "file" for f in fields) or len(fields) >= 4
        if has_form and ats not in detect.AGGREGATORS:
            return page
        nxt = _click_apply(page)
        if not nxt:
            return page
        page = nxt
        page.wait_for_timeout(2500)
    return page


def learn_board(store: Store, url: str) -> None:
    """Le Scout suivra désormais chaque jour la page carrières de cette entreprise."""
    import json

    from ...sources import board_from_url

    found = board_from_url(url)
    if not found:
        return
    kind, slug = found
    try:
        learned = json.loads(store.get_setting("learned_boards", "{}") or "{}")
    except ValueError:
        learned = {}
    if slug not in learned.get(kind, []):
        learned.setdefault(kind, []).append(slug)
        store.set_setting("learned_boards", json.dumps(learned))
        print(f"  📌 nouvelle page carrières suivie ({kind})")


def _shot(page, store: Store, job: Job, name: str) -> tuple[str, bytes]:
    data = page.screenshot(full_page=True, type="jpeg", quality=60)
    return store.put_file(f"{job.id}/{name}.jpg", data, "image/jpeg"), data


def _handle_verification(page, job: Job, started: datetime) -> None:
    hints = [detect.ats_from_url(page.url), *job.company.lower().split()[:2]]
    found = mail.wait_for_verification(started, hints) if mail.configured() else {}
    if not found:
        raise Blocked("le site attend une vérification par e-mail qui n'est pas arrivée")
    if found.get("code"):
        frame = form.best_frame(page)
        for f in form.extract(frame):
            if re.search(r"code|otp|pin|verification|vérification", f["label"], re.I):
                frame.locator(f'[data-jh="{f["id"]}"]').fill(found["code"])
                break
        for b in form.buttons(frame):
            if re.search(r"verify|vérifier|valider|confirm|submit|continuer|continue|weiter", b["text"], re.I):
                frame.locator(f'[data-jh-btn="{b["i"]}"]').click()
                break
    elif found.get("link"):
        page.goto(found["link"], wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(4000)


CHECK = """Tu contrôles le travail d'un robot de candidature avant {moment}.
Offre : {title} · {company}
Champs remplis par le robot : {filled}
Texte visible de la page (début) :
{text}

Renvoie ce JSON : {{"state": "form_ready" | "bot_check" | "login" | "job_listing" | "error" | "confirmation" | "other",
"reason": "une phrase en français"}}
- form_ready : un formulaire de candidature pour CE poste, rempli avec les infos du candidat, prêt à être envoyé.
- bot_check : la page demande de prouver qu'on est humain, ou bloque l'accès.
- confirmation : la candidature a bien été reçue."""


def verify(page, job: Job, moment: str, filled: list[str]) -> dict:
    """Double contrôle avant de dire « prêt » ou « envoyé » : règles, puis lecture de la page par l'IA."""
    hint = detect.bot_check(page)
    if hint:
        return {"state": "bot_check", "reason": hint}
    if not llm.available():
        return {"state": "form_ready" if moment != "confirmation" else "confirmation", "reason": ""}
    try:
        return llm.complete_json(CHECK.format(
            moment={"ready": "de déclarer le dossier prêt", "submit": "le clic final d'envoi",
                    "confirmation": "de compter la candidature comme envoyée"}[moment],
            title=job.title, company=job.company, filled=", ".join(filled[:20]) or "aucun",
            text=detect.page_text(page, 2500)), max_tokens=300)
    except Exception:
        return {"state": "form_ready" if moment != "confirmation" else "other", "reason": "contrôle IA indisponible"}


def fill_and_submit(page, job: Job, files: dict, store: Store) -> str:
    """Remplit le formulaire étape par étape. Renvoie 'submitted' ou 'dry_run'."""
    total, uploaded, email_done, filled_labels = 0, 0, False, []
    for step in range(MAX_STEPS):
        dismiss_cookies(page)
        if detect.captcha_state(page) == "blocking":
            raise Blocked("CAPTCHA à résoudre")
        if detect.login_wall(page):
            if not (settings()["apply"]["allow_account_creation"] and _try_account(page)):
                raise Blocked("le site demande un compte")
        frame = form.best_frame(page)
        fields = form.extract(frame)
        answers = form.plan(fields, job)
        result = form.fill(frame, fields, answers, files)
        if result.blocking:
            raise Blocked("questions sans réponse sûre : " + " ; ".join(result.blocking[:4]))
        total += result.filled
        uploaded += result.files
        email_done = email_done or result.email
        by_id = {f["id"]: f["label"] for f in fields}
        filled_labels += [by_id.get(fid, "") for fid, v in answers.items() if v not in (form.UNKNOWN, form.SKIP)]
        btns = [b for b in form.buttons(frame) if not b.get("cookie") and not THIRD_PARTY.search(b["text"])
                and not re.search(r"sign in|connexion|log ?in|se connecter|anmelden", b["text"], re.I)]
        btns.sort(key=lambda b: not b.get("inForm"))   # d'abord les boutons du formulaire
        nxt = next((b for b in btns if any(w in b["text"].lower() for w in detect.NEXT_WORDS)), None)
        sub = next((b for b in btns if any(w in b["text"].lower() for w in detect.SUBMIT_WORDS)), None)
        if nxt and not (sub and step > 0 and result.filled == 0):
            safe_click(frame.locator(f'[data-jh-btn="{nxt["i"]}"]'))
            page.wait_for_timeout(3000)
            continue
        if not sub:
            raise Blocked("bouton d'envoi introuvable")
        # garde-fou : un vrai formulaire de candidature, vraiment rempli
        if total < 3 or not (uploaded or email_done):
            raise Blocked("pas de formulaire de candidature rempli sur la page")
        check = verify(page, job, "submit" if live(job) else "ready", filled_labels)
        if check.get("state") != "form_ready":
            raise Blocked(_explain(check))
        if not live(job):
            return "dry_run"
        started = datetime.now(UTC)
        safe_click(frame.locator(f'[data-jh-btn="{sub["i"]}"]'))
        page.wait_for_timeout(6000)
        if detect.is_success(page):
            return "submitted"
        if detect.captcha_state(page) == "blocking":
            raise Blocked("CAPTCHA affiché à l'envoi")
        if detect.asks_email_check(page) or any(
                re.search(r"code|otp|verification", f["label"], re.I) for f in form.extract(form.best_frame(page))):
            _handle_verification(page, job, started)
            if detect.is_success(page):
                return "submitted"
            continue
        if form.invalid_fields(form.best_frame(page)):
            continue  # on retente l'étape avec les champs signalés
        # pas de message clair : on ne compte l'envoi que si l'IA lit une vraie confirmation
        if len(form.extract(form.best_frame(page))) < 2:
            check = verify(page, job, "confirmation", filled_labels)
            if check.get("state") == "confirmation":
                return "submitted"
            raise Blocked("envoi non confirmé : " + _explain(check))
    raise Blocked("formulaire trop long ou envoi non confirmé")


def _explain(check: dict) -> str:
    labels = {"bot_check": "contrôle anti-robot (CAPTCHA)", "login": "le site demande un compte",
              "job_listing": "la page montre l'annonce, pas le formulaire", "error": "le site affiche une erreur"}
    reason = check.get("reason", "")
    return labels.get(check.get("state"), "page inattendue") + (f" : {reason}" if reason else "")


def _try_account(page) -> bool:
    """Crée un compte candidat (ou se connecte) avec ATS_PASSWORD, si tu l'as défini."""
    from ...config import env

    if not env("ATS_PASSWORD"):
        return False
    for word in ("create account", "créer un compte", "sign up", "register", "s'inscrire", "registrieren",
                 "new user", "nouvel utilisateur"):
        loc = page.get_by_role("link", name=re.compile(word, re.I)).or_(
            page.get_by_role("button", name=re.compile(word, re.I))).first
        try:
            if loc.count() and loc.is_visible():
                loc.click(timeout=5000)
                page.wait_for_timeout(3000)
                return True  # le formulaire d'inscription est rempli à l'étape suivante
        except Exception:
            continue
    return False


def apply_web(job: Job, store: Store) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
        files = {"cv": str(Path(tmp) / Path(job.cv_path).name), "letter": str(Path(tmp) / Path(job.letter_path).name)}
        Path(files["cv"]).write_bytes(store.get_file(job.cv_path))
        Path(files["letter"]).write_bytes(store.get_file(job.letter_path))
        browser = pw.chromium.launch(**writer._launch_args())
        ctx = browser.new_context(locale="fr-CH", timezone_id="Europe/Zurich", viewport={"width": 1280, "height": 900},
                                  user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                             "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
        page = ctx.new_page()
        try:
            page = resolve(page, job)
            job.apply_url = page.url
            job.ats = detect.ats_from_url(page.url)
            learn_board(store, page.url)
            full = detect.page_text(page)
            if len(full) > len(job.description):
                job.description = full
            outcome = fill_and_submit(page, job, files, store)
            shot_path, shot = _shot(page, store, job, "formulaire" if outcome == "dry_run" else "confirmation")
            job.analysis = {**job.analysis, "screenshot": shot_path}
            if outcome == "submitted":
                job.applied_at = now_iso()
                store.set_status(job, Status.APPLIED, route="web", ats=job.ats)
            else:
                store.set_status(job, Status.READY, route="web", ats=job.ats, dry_run=True)
                pass  # visible dans le suivi, rubrique « À vérifier »
        except Blocked:
            try:
                shot_path, _ = _shot(page, store, job, "blocage")
                job.analysis = {**job.analysis, "screenshot": shot_path}
            except Exception:
                pass
            raise
        finally:
            browser.close()


# ----------------------------------------------------------------------------- boucle
def handoff(job: Job, store: Store, reason: str) -> None:
    """Tu reprends la main : tout arrive sur ton téléphone."""
    job.notes = reason
    store.set_status(job, Status.NEEDS_YOU, reason=reason)
    # Pas d'e-mail immédiat : le dossier apparaît dans le point du jour et dans le suivi (CV, lettre, lien).


def apply(job: Job, store: Store) -> str:
    reason = guard(job, store)
    if reason:
        print(f"  ⏭️ {job.label} : {reason}")
        return "skipped"
    try:
        if not job.cv_path:
            writer.write(job, store)
        if job.source == "vie":
            raise Blocked("candidature V.I.E à envoyer depuis ton espace Business France (mon-vie-via), "
                          "avec le CV et la lettre préparés")
        if job.contact_email and not job.url:
            apply_by_email(job, store)
        else:
            try:
                apply_web(job, store)
            except Blocked:
                if job.contact_email:  # plan B : l'annonce donne une adresse e-mail
                    apply_by_email(job, store)
                else:
                    raise
    except Blocked as exc:
        print(f"  ✋ transmis : {exc}")
        handoff(job, store, str(exc))
        return "needs_you"
    except Exception as exc:
        import traceback

        tb = traceback.format_exc()
        # journal public d'Actions : type d'erreur et ligne de code seulement, jamais l'entreprise
        where = [ln.strip() for ln in tb.splitlines() if ln.strip().startswith("File ") and "jobhunter" in ln][-2:]
        print(f"  ⚠️ erreur technique : {type(exc).__name__} · {' | '.join(where)} · {str(exc)[:160]}")
        job.analysis = {**job.analysis, "tech_retries": job.analysis.get("tech_retries", 0) + 1, "error": tb[-1500:]}
        job.notes = f"{type(exc).__name__}: {exc}"[:500]
        handoff(job, store, f"erreur technique ({type(exc).__name__})")
        return "error"
    if job.status == Status.APPLIED.value:
        pass  # comptée dans le point du jour
    return job.status


def run(store: Store, job_id: str | None = None, approved_only: bool = False) -> dict:
    if job_id:
        jobs = [j for j in [store.get(job_id)] if j]
    elif approved_only:
        jobs = [j for j in store.list([Status.TO_APPLY.value]) if j.analysis.get("approved")]
        if not jobs:
            return {}
    else:
        jobs = sorted(store.list([Status.TO_APPLY.value]), key=lambda j: -(j.score or 0))
        # une seconde chance pour les dossiers tombés sur une erreur technique
        jobs += [j for j in store.list([Status.NEEDS_YOU.value])
                 if j.notes.startswith("erreur technique")
                 and j.analysis.get("tech_retries", 0) < 2]
    counts: dict[str, int] = {}
    delay = settings()["apply"]["delay_between_seconds"]
    attempts = 0
    for i, job in enumerate(jobs):
        if attempts >= settings()["apply"]["max_per_day"]:
            break  # le reste attend le prochain passage
        outcome = apply(job, store)
        attempts += outcome != "skipped"
        counts[outcome] = counts.get(outcome, 0) + 1
        if outcome == "skipped" and "quota" in (guard(job, store) or ""):
            break
        if i < len(jobs) - 1 and outcome != "skipped":
            time.sleep(delay)
    mode = "envoi réel" if live() else "simulation"
    print(f"📨 Postulant ({mode}) : {counts}")
    return counts
