"""
Agent 4 · Rédacteur : CV adapté (mots-clés ATS) + lettre de motivation, pour chaque offre.

Règle d'or : il réorganise et reformule ton vrai parcours, il n'invente rien.
- les compétences affichées viennent de la liste blanche du profil maître ;
- chaque texte généré est contrôlé (technos inventées, chiffres inventés, tournures « IA ») ;
- en cas d'échec du contrôle, il régénère une fois puis retombe sur ton texte d'origine.
"""

from __future__ import annotations

import re
from datetime import date

import requests
from jinja2 import Environment, FileSystemLoader, select_autoescape

from .. import llm
from ..config import ROOT, Contact, full_name, profile
from ..models import Job, company_key
from ..store import Store
from . import analyst, skills

TEMPLATE_VERSION = 2  # à incrémenter quand la mise en page du CV change : les dossiers en attente sont refaits

MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
             "octobre", "novembre", "décembre"]

jinja = Environment(loader=FileSystemLoader(ROOT / "jobhunter" / "templates"),
                    autoescape=select_autoescape(["html"]))


def cv_lang(job: Job) -> str:
    """CV et lettre dans la langue de l'annonce : français si elle est en français, anglais sinon
    (anglais aussi pour une annonce en allemand)."""
    lang = job.analysis.get("offer_language") or job.language or analyst.detect_language(
        f"{job.title} {job.description}")
    return "fr" if lang == "fr" else "en"


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", company_key(text) or "entreprise").strip("_")[:40]


# ----------------------------------------------------------------------------- texte de l'offre
def ensure_description(job: Job, min_len: int = 800) -> None:
    """Les API ne donnent qu'un extrait : on essaie de récupérer l'annonce complète."""
    if len(job.description) >= min_len or not job.url:
        return
    try:
        r = requests.get(job.url, timeout=25, headers={"User-Agent": "Mozilla/5.0"}, allow_redirects=True)
        text = re.sub(r"<(script|style|nav|footer|header).*?</\1>", " ", r.text, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) > len(job.description):
            job.description = text[:9000]
    except requests.RequestException:
        pass


# ----------------------------------------------------------------------------- contrôles
def _allowed_numbers(job: Job) -> set[str]:
    c = Contact()
    blob = f"{profile()} {job.title} {job.description} {c.phone} {c.address} {c.postal_code}"
    nums = set(re.findall(r"\d+", blob))
    year = date.today().year
    return nums | {str(y) for y in range(2019, year + 2)}


def problems(text: str, job: Job) -> list[str]:
    out = [f"techno absente du profil : {t}" for t in skills.invented(text)]
    out += [f"tournure à éviter : « {p} »" for p in skills.style_problems(text)]
    allowed = _allowed_numbers(job)
    out += [f"chiffre inventé : {n}" for n in re.findall(r"\d+", text) if n not in allowed]
    return out


# ----------------------------------------------------------------------------- génération
STYLE_FR = """Style : celui de Lyes, simple et direct. Phrases courtes, vocabulaire courant, à la première
personne. Des faits concrets tirés de son parcours, pas d'adjectifs creux. Pas de tiret long (—),
pas de « passionné », « dynamique », « fort de », « n'hésitez pas », « je suis convaincu »,
« valeur ajoutée », « relever des défis ». Ça doit sonner écrit par une personne, pas par une IA."""

STYLE_EN = """Style: Lyes's own voice, plain and direct. Short sentences, everyday words, first person.
Concrete facts from his background, no empty adjectives. No em dash (—), no "passionate",
"excited", "thrilled", "leverage", "dynamic", "synergy", "I am confident that".
It must read like a person wrote it, not an AI."""

PROMPT = """Tu prépares la candidature de {name} pour l'offre ci-dessous. Langue de sortie : {lang_name}.

## Parcours réel (seule source autorisée, n'invente AUCUNE expérience, techno, chiffre ou diplôme)
{background}

## Compétences autorisées (liste fermée)
{whitelist}

## Offre
{title} · {company} · {location}
{description}

## Analyse
Points forts : {matched}
Angle conseillé : {angle}

{style}
{internship}
Renvoie ce JSON :
{{
  "summary": "profil du CV en 3 phrases max, réécrit pour ce poste, qui reprend naturellement les mots-clés de l'offre QUI SONT dans les compétences autorisées",
  "bullet_order": [ids des réalisations EssilorLuxottica, de la plus pertinente à la moins pertinente, parmi {bullet_ids}],
  "top_skills": [8 compétences de la liste autorisée, les plus utiles pour ce poste],
  "letter": {{
    "subject": "objet de la lettre",
    "greeting": "formule d'appel (nom du recruteur s'il est dans l'offre, sinon Madame, Monsieur / Dear Hiring Manager)",
    "paragraphs": ["pourquoi ce poste et cette entreprise (précis, tiré de l'offre)", "ce que j'ai fait qui répond au besoin (faits réels)", "disponibilité, permis B à Genève, envie d'en parler"],
    "closing": "formule de fin courte, usage suisse"
  }},
  "email_body": "e-mail de candidature de 4 à 6 lignes qui accompagne le CV et la lettre en pièces jointes",
  "why_us": "2 phrases pour un champ de formulaire « Pourquoi ce poste ? »"
}}
La lettre fait 170 à 230 mots au total."""


def _background(lang: str) -> str:
    p = profile()
    lines = [p["summary"][lang]]
    for exp in p["experience"]:
        lines.append(f"{exp['company']} ({exp['period'][lang]}) : {exp['role'][lang]}")
        lines += [f"  [{b['id']}] {b[lang]}" for b in exp["bullets"]]
    lines += [f"Projet : {pr['name'][lang]} : {pr[lang]}" for pr in p["projects"]]
    lines += [e[lang] for e in p["education"]]
    lines += ["Certifications : " + ", ".join(p["certifications"]), "Langues : " + ", ".join(p["languages"][lang])]
    return "\n".join(lines)


def _core_bullets() -> list[dict]:
    return next(e for e in profile()["experience"] if e.get("core"))["bullets"]


def fallback_plan(job: Job, lang: str) -> dict:
    """Version sans IA : ton texte d'origine, compétences de l'offre mises en avant."""
    p = profile()
    top = skills.keep_known(job.analysis.get("matched_skills", [])) or skills.found_in(job.description)
    for s in skills.whitelist():
        if len(top) >= 8:
            break
        if s not in top:
            top.append(s)
    if lang == "fr":
        letter = {
            "subject": f"Candidature : {job.title}",
            "greeting": "Madame, Monsieur,",
            "paragraphs": [
                f"Je vous propose ma candidature pour le poste de {job.title} chez {job.company}.",
                "Pendant trois ans d'alternance chez EssilorLuxottica, j'ai construit et repris des tableaux de bord "
                "pour les équipes ventes, stocks et supply chain, préparé des données sur Databricks en SQL et PySpark, "
                "et développé un chatbot interne basé sur le RAG.",
                "Je vis à Genève avec un permis B et je suis disponible tout de suite. "
                "Je serais heureux d'en parler avec vous.",
            ],
            "closing": "Meilleures salutations,",
        }
        email = (f"Madame, Monsieur,\n\nVous trouverez ci-joint mon CV et ma lettre de motivation pour le poste "
                 f"de {job.title}.\n\nMeilleures salutations,\n{full_name()}")
    else:
        letter = {
            "subject": f"Application: {job.title}",
            "greeting": "Dear Hiring Manager,",
            "paragraphs": [
                f"I would like to apply for the {job.title} position at {job.company}.",
                "During a three-year apprenticeship at EssilorLuxottica, I built and took over dashboards for the "
                "sales, inventory and supply chain teams, prepared data on Databricks with SQL and PySpark, and built "
                "an internal RAG chatbot.",
                "I live in Geneva with a B permit and I am available now. I would be glad to talk about it.",
            ],
            "closing": "Kind regards,",
        }
        email = (f"Dear Hiring Manager,\n\nPlease find attached my CV and cover letter for the {job.title} "
                 f"position.\n\nKind regards,\n{full_name()}")
    return {"summary": p["summary"][lang], "bullet_order": [b["id"] for b in _core_bullets()],
            "top_skills": top[:8], "letter": letter, "email_body": email, "why_us": letter["paragraphs"][0],
            "generated": False}


INTERNSHIP_NOTE = {
    "fr": "C'est un stage : dans le dernier paragraphe de la lettre, dis simplement que tu cherches un stage qui "
          "peut déboucher sur un poste, et que tu serais motivé à rester dans l'équipe ensuite. Une phrase, sans insister.\n",
    "en": "This is an internship: in the last paragraph of the letter, say simply that you are looking for an internship "
          "that can lead to a permanent role, and that you would be keen to stay with the team afterwards. One sentence, "
          "no pushing.\n",
}


def tailor(job: Job, lang: str) -> dict:
    if not llm.available():
        return fallback_plan(job, lang)
    prompt = PROMPT.format(
        name=full_name(), lang_name="français" if lang == "fr" else "English", background=_background(lang),
        whitelist=", ".join(skills.whitelist()), title=job.title, company=job.company, location=job.location,
        description=job.description[:4500], matched=", ".join(job.analysis.get("matched_skills", [])),
        angle=job.analysis.get("angle", ""), style=STYLE_FR if lang == "fr" else STYLE_EN,
        bullet_ids=", ".join(b["id"] for b in _core_bullets()),
        internship=INTERNSHIP_NOTE[lang] if analyst.is_internship(job) else "",
    )
    feedback = ""
    for _ in range(2):
        try:
            plan = llm.complete_json(prompt + feedback, max_tokens=2200)
        except Exception:
            break
        letter = plan.get("letter") or {}
        texts = [plan.get("summary", ""), plan.get("email_body", ""), plan.get("why_us", ""),
                 letter.get("subject", ""), *letter.get("paragraphs", [])]
        issues = problems("\n".join(texts), job)
        if not issues and letter.get("paragraphs"):
            plan["top_skills"] = skills.keep_known(plan.get("top_skills", []))[:8] or \
                fallback_plan(job, lang)["top_skills"]
            ids = [b["id"] for b in _core_bullets()]
            order = [i for i in plan.get("bullet_order", []) if i in ids]
            plan["bullet_order"] = order + [i for i in ids if i not in order]
            plan["generated"] = True
            return plan
        feedback = "\n\nCorrige ces problèmes et renvoie tout le JSON : " + "; ".join(issues)
    return fallback_plan(job, lang)


# ----------------------------------------------------------------------------- rendu PDF
def _skill_name(skill: str, lang: str) -> str:
    names = profile().get(f"skill_names_{lang}") or {}
    return names.get(skill, skill)


ICONS = {  # pictogrammes des cartes de compétences, au trait rouge
    "chart": '<svg viewBox="0 0 24 24" fill="none" stroke="#D52B1E" stroke-width="2.2"><path d="M5 20V13M10 20V8M15 20V11M20 20V4"/></svg>',
    "funnel": '<svg viewBox="0 0 24 24" fill="none" stroke="#D52B1E" stroke-width="2.2" stroke-linejoin="round"><path d="M3 4h18l-7 9v6l-4 2v-8z"/></svg>',
    "cloud": '<svg viewBox="0 0 24 24" fill="none" stroke="#D52B1E" stroke-width="2.2" stroke-linejoin="round"><path d="M7 18h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.4 1.5A3.3 3.3 0 0 0 7 18z"/></svg>',
    "nodes": '<svg viewBox="0 0 24 24" fill="none" stroke="#D52B1E" stroke-width="2.2"><circle cx="12" cy="12" r="2.5"/><circle cx="5" cy="5" r="2"/><circle cx="19" cy="5" r="2"/><circle cx="5" cy="19" r="2"/><circle cx="19" cy="19" r="2"/><path d="M6.5 6.5l3.7 3.7M17.5 6.5l-3.7 3.7M6.5 17.5l3.7-3.7M17.5 17.5l-3.7-3.7"/></svg>',
    "spark": '<svg viewBox="0 0 24 24" fill="none" stroke="#D52B1E" stroke-width="2.2" stroke-linejoin="round"><path d="M12 3l2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2z"/></svg>',
    "branch": '<svg viewBox="0 0 24 24" fill="none" stroke="#D52B1E" stroke-width="2.2"><circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="8" r="2"/><path d="M6 7v10M18 10c0 4-6 3-11.5 7.5"/></svg>',
}


def _qr_svg(url: str) -> str:
    try:
        import segno

        qr = segno.make(url, error="m")
        size = qr.symbol_size(scale=1, border=0)[0]
        svg = qr.svg_inline(scale=1, border=0, dark="#16191D")
        return re.sub(r'width="\d+" height="\d+"', f'viewBox="0 0 {size} {size}" shape-rendering="crispEdges"', svg, count=1)
    except Exception:
        return ""


def render_cv_html(plan: dict, lang: str, job: Job | None = None, density: str = "") -> str:
    """CV au format suisse, même mise en page que le CV général de Lyes (2 pages)."""
    p = profile()
    exps = []
    for exp in p["experience"]:
        bullets = {b["id"]: b[lang] for b in exp["bullets"]}
        order = plan["bullet_order"] if exp.get("core") else list(bullets)
        exps.append({"company": exp["company"], "period": exp["period"][lang], "place": exp["place"][lang],
                     "role": exp["role"][lang], "bullets": [bullets[i] for i in order if i in bullets]})
    offer_skills = set(plan["top_skills"])
    projects = sorted(p["projects"], key=lambda pr: -len(offer_skills & set(skills.keep_known(pr["tags"]))))
    groups = [{"name": g["group"][lang], "desc": (g.get("desc") or {}).get(lang, ""), "icon": g.get("icon", "chart"),
               "items": [{"name": _skill_name(s, lang), "hit": s in offer_skills} for s in g["items"]]}
              for g in p["skills"]]
    groups.sort(key=lambda g: -sum(i["hit"] for i in g["items"]))  # le plus utile pour l'offre en premier
    languages = []
    for item in p["languages"][lang]:
        head, _, rest = item.partition(",")
        languages.append((head, f",{rest}" if rest else ""))
    education = [{"title": e.get("title", {}).get(lang, e[lang]), "meta": e.get("meta", {}).get(lang, ""),
                  "bullets": [b[lang] for b in e.get("bullets", [])]} for e in p["education"]]
    certs = p["certifications"]
    half = (len(certs) + 1) // 2
    return jinja.get_template("cv.html").render(
        lang=lang, p=p, contact=Contact(), summary=plan["summary"], experiences=exps, density=density,
        projects=[{"name": pr["name"][lang], "link": pr["link"], "text": pr[lang]} for pr in projects],
        groups=groups, languages=languages, education=education, icons=ICONS,
        certs_left=certs[:half], certs_right=certs[half:], qr=_qr_svg("https://" + p["identity"]["portfolio"]),
        target=job.title if job else "",
    )


def render_letter_html(plan: dict, job: Job, lang: str) -> str:
    today = date.today()
    when = (f"Genève, le {today.day} {MONTHS_FR[today.month - 1]} {today.year}" if lang == "fr"
            else f"Geneva, {today.strftime('%d %B %Y')}")
    return jinja.get_template("letter.html").render(
        lang=lang, p=profile(), contact=Contact(), letter=plan["letter"], job=job, when=when, name=full_name())


def typography(html: str) -> str:
    """Espaces insécables : « 30 % » et « Profil : » ne se coupent pas en fin de ligne."""
    return re.sub(r" (?=[%:;?!»])", "\u00a0", html).replace("« ", "«\u00a0")


def page_count(pdf: bytes) -> int:
    from io import BytesIO

    from pypdf import PdfReader

    return len(PdfReader(BytesIO(pdf)).pages)


def html_to_pdf(html: str, footer: str = "") -> bytes:
    from playwright.sync_api import sync_playwright

    html = typography(html)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**_launch_args())
        page = browser.new_page()
        page.set_content(html, wait_until="networkidle")
        options = {"format": "A4", "print_background": True, "prefer_css_page_size": True}
        if footer:
            options.update(display_header_footer=True, header_template="<span></span>", footer_template=(
                '<div style="width:100%;margin:0 16mm;padding-top:5px;border-top:0.8px solid #D6D9D3;'
                'font-family:Inter,Arial,sans-serif;font-size:8px;color:#8D97A6;display:flex;'
                f'justify-content:space-between"><span>{footer}</span>'
                '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>'))
        pdf = page.pdf(**options)
        browser.close()
    return pdf


def _launch_args() -> dict:
    import os
    import shutil

    exe = os.getenv("CHROME_PATH") or ""
    if not exe and not os.getenv("CI"):
        exe = shutil.which("google-chrome") or ""
    return {"headless": True, **({"executable_path": exe} if exe else {})}


def write(job: Job, store: Store) -> Job:
    ensure_description(job)
    lang = cv_lang(job)
    plan = tailor(job, lang)
    base = f"{job.id}/CV_Lyes_Toumi_{slug(job.company)}"
    footer = f"{full_name()} · {profile()['identity']['headline'][lang]}"
    for density in ("", "tight", "tight tighter"):   # toujours 2 pages, comme le CV de référence
        cv_pdf = html_to_pdf(render_cv_html(plan, lang, job, density), footer=footer)
        if page_count(cv_pdf) <= 2:
            break
    letter_pdf = html_to_pdf(render_letter_html(plan, job, lang))
    job.cv_path = store.put_file(f"{base}.pdf", cv_pdf, "application/pdf")
    letter_name = "Lettre" if lang == "fr" else "Cover_letter"
    job.letter_path = store.put_file(f"{job.id}/{letter_name}_Lyes_Toumi_{slug(job.company)}.pdf", letter_pdf,
                                     "application/pdf")
    letter = plan["letter"]
    job.letter_text = "\n\n".join([letter["greeting"], *letter["paragraphs"], letter["closing"], full_name()])
    job.analysis = {**job.analysis, "email_body": plan["email_body"], "why_us": plan.get("why_us", ""),
                    "letter_subject": letter["subject"], "cv_lang": lang, "ai_written": plan.get("generated", False),
                    "cv_template": TEMPLATE_VERSION,
                    "keywords_covered": skills.keep_known(plan["top_skills"])}
    store.save(job, "documents", cv=job.cv_path, letter=job.letter_path, ai=plan.get("generated", False))
    return job
