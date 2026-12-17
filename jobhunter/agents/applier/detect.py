"""Reconnaissance de la page : quel ATS, CAPTCHA, mur de connexion, succès."""

from __future__ import annotations

import re
from urllib.parse import urlparse

ATS_PATTERNS = {
    "greenhouse": r"greenhouse\.io",
    "lever": r"lever\.co",
    "smartrecruiters": r"smartrecruiters\.com",
    "workable": r"workable\.com",
    "personio": r"personio\.(de|com)",
    "recruitee": r"recruitee\.com",
    "teamtailor": r"teamtailor\.com",
    "workday": r"myworkdayjobs\.com|workday\.com",
    "successfactors": r"successfactors\.(com|eu)|sapsf\.",
    "abacus": r"abacuscity\.ch|abacus",
    "umantis": r"umantis\.com",
    "softgarden": r"softgarden\.(io|de)",
    "jobs.ch": r"jobs\.ch|jobup\.ch",
    "linkedin": r"linkedin\.com",
    "indeed": r"indeed\.",
    "adzuna": r"adzuna\.",
    "jooble": r"jooble\.",
}

# Sites où l'on ne remplit jamais rien automatiquement (comptes personnels à protéger).
NEVER_AUTOMATE = {"linkedin", "indeed"}
AGGREGATORS = {"adzuna", "jooble"}

APPLY_WORDS = ["postuler", "apply", "candidater", "bewerben", "postulez", "envoyer ma candidature",
               "apply now", "apply for this job", "je postule", "go to vacancy", "voir l'offre",
               "to the job ad", "zur stellenanzeige", "view job"]
NEXT_WORDS = ["next", "suivant", "continuer", "continue", "weiter", "étape suivante", "save and continue",
              "enregistrer et continuer"]
SUBMIT_WORDS = ["submit", "envoyer", "soumettre", "postuler", "apply", "send", "absenden", "bewerben",
                "terminer", "finish", "valider ma candidature", "submit application", "envoyer la candidature"]
SUCCESS_PATTERNS = [
    r"thank(s| you) for (your )?(applying|application|interest)", r"application (has been )?(submitted|received|sent)",
    r"we('ve| have) received your application", r"successfully (submitted|applied)",
    r"merci (pour|de) votre candidature", r"votre candidature (a bien été|a été) (envoyée|reçue|transmise|enregistrée)",
    r"candidature (envoyée|transmise|enregistrée) avec succès", r"vielen dank für ihre bewerbung",
    r"ihre bewerbung (wurde|ist) (erfolgreich )?(eingegangen|übermittelt|versendet)",
]
EMAIL_CHECK_PATTERNS = [r"check your (e-?mail|inbox)", r"vérifiez votre (boîte|e-?mail|messagerie)",
                        r"consultez votre (boîte|e-?mail)", r"we('ve| have) sent (you )?an? (e-?mail|code|link)",
                        r"nous vous avons envoyé un (e-?mail|code|lien)", r"bestätigen sie ihre e-?mail"]


def ats_from_url(url: str) -> str:
    host = urlparse(url).netloc.lower() + urlparse(url).path.lower()
    for name, pattern in ATS_PATTERNS.items():
        if re.search(pattern, host):
            return name
    return "company_site"


BOT_TEXT = re.compile(
    r"verify (that )?you are (a )?human|v[ée]rifi\w* (que )?vous [êe]tes (un )?humain|are you a robot|"
    r"[êe]tes-vous un robot|i'?m not a robot|je ne suis pas un robot|ich bin kein roboter|press (and|&) hold|"
    r"appuyez (et|puis) maintenez|checking (if the site connection is secure|your browser)|v[ée]rification de votre "
    r"navigateur|just a moment|un instant|pardon our interruption|unusual traffic|trafic inhabituel|"
    r"access denied|acc[èe]s refus[ée]|zugriff verweigert|request blocked|requ[êe]te bloqu[ée]e|"
    r"security check|contr[ôo]le de s[ée]curit[ée]|bot detection|automated (access|queries)|solve (the|this) (puzzle|challenge)",
    re.I)
BOT_FRAMES = re.compile(r"captcha-delivery\.com|geo\.captcha|perimeterx|px-cdn|px-captcha|hcaptcha|recaptcha/api2/"
                        r"(anchor|bframe)|challenges\.cloudflare|turnstile|arkoselabs|funcaptcha|_incapsula_|"
                        r"datadome|kasada", re.I)


def bot_check(page) -> str | None:
    """Page de contrôle anti-robot (Cloudflare, DataDome, PerimeterX, reCAPTCHA…) ? Renvoie un indice ou None.
    Une vérification automatique (« Just a moment… ») a droit à quelques secondes pour passer seule."""
    for _ in range(3):
        hint = _bot_hint(page)
        if not hint or not re.search(r"just a moment|un instant|checking", hint, re.I):
            return hint
        page.wait_for_timeout(6000)
    return _bot_hint(page)


def _bot_hint(page) -> str | None:
    try:
        title = page.title() or ""
    except Exception:
        title = ""
    text = page_text(page, 3000)
    for fr in page.frames:
        if BOT_FRAMES.search(fr.url or "") and "size=invisible" not in (fr.url or ""):
            try:
                el = fr.frame_element()
                box = el.bounding_box()
                if box and box["width"] > 30 and box["height"] > 30:
                    return f"contrôle anti-robot ({BOT_FRAMES.search(fr.url).group(0)})"
            except Exception:
                return "contrôle anti-robot"
    try:
        if page.evaluate("""() => !!document.querySelector('#challenge-form, #challenge-running, [id^="cf-chl"],
              .cf-browser-verification, #px-captcha, .g-recaptcha:not([data-size=invisible]), .h-captcha, .cf-turnstile,
              iframe[src*="captcha-delivery"]')"""):
            return "contrôle anti-robot"
    except Exception:
        pass
    # texte court + mots typiques : c'est une page de blocage, pas une annonce qui cite « captcha » en passant
    match = BOT_TEXT.search(f"{title} {text[:1500]}")
    if match and (len(text) < 1800 or BOT_TEXT.search(title)):
        return f"page anti-robot (« {match.group(0)} »)"
    return None


def captcha_state(page) -> str:
    """'none' | 'invisible' (badge seul, on tente) | 'blocking' (défi visible : on s'arrête)."""
    if bot_check(page):
        return "blocking"
    try:
        return page.evaluate("""() => {
          const vis = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
            return r.width > 30 && r.height > 30 && s.visibility !== 'hidden' && s.display !== 'none'; };
          const frames = [...document.querySelectorAll('iframe')];
          const blocking = frames.some(f => /recaptcha\\/api2\\/(anchor|bframe)|hcaptcha|turnstile|challenges\\.cloudflare|arkoselabs|funcaptcha/.test(f.src || '')
                                          && vis(f) && !/size=invisible/.test(f.src || ''));
          if (blocking) return 'blocking';
          if (document.querySelector('.h-captcha, .cf-turnstile, #px-captcha')) return 'blocking';
          if (document.querySelector('.grecaptcha-badge, iframe[src*="recaptcha"]')) return 'invisible';
          return 'none';
        }""")
    except Exception:
        return "none"


def page_text(page, limit: int = 12000) -> str:
    try:
        return re.sub(r"\s+", " ", page.inner_text("body"))[:limit]
    except Exception:
        return ""


def is_success(page) -> bool:
    text = page_text(page, 6000).lower()
    url = page.url.lower()
    return any(re.search(p, text) for p in SUCCESS_PATTERNS) or bool(
        re.search(r"/(thank|thanks|merci|confirmation|success|applied)", url))


def asks_email_check(page) -> bool:
    text = page_text(page, 6000).lower()
    return any(re.search(p, text) for p in EMAIL_CHECK_PATTERNS)


def login_wall(page) -> bool:
    """Page de connexion sans formulaire de candidature (Workday, SuccessFactors, jobs.ch…)."""
    try:
        return page.evaluate("""() => {
          const visible = el => el.offsetParent !== null;
          const pw = [...document.querySelectorAll('input[type=password]')].filter(visible).length;
          const files = [...document.querySelectorAll('input[type=file]')].length;
          const fields = [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]), textarea, select')]
                          .filter(visible).length;
          return pw > 0 && files === 0 && fields <= 6;
        }""")
    except Exception:
        return False
