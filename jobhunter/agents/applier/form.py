"""
Remplissage générique de formulaires de candidature.

1. On lit tous les champs visibles (libellé, type, options, obligatoire).
2. Les champs classiques (nom, e-mail, téléphone, CV, lettre…) sont remplis par des règles.
3. Les questions restantes sont confiées au LLM, qui répond uniquement à partir du profil.
   S'il ne sait pas répondre honnêtement à une question obligatoire, on s'arrête et on te prévient.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ... import llm
from ...config import Contact, env, profile
from ...models import Job

EXTRACT_JS = r"""
() => {
  const out = []; let i = 0; const groups = {};
  const visible = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const clean = t => (t || '').replace(/\s+/g, ' ').replace(/\*/g, '').trim().slice(0, 220);
  const labelOf = el => {
    let t = '';
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = l.innerText; }
    if (!t && el.closest('label')) t = el.closest('label').innerText;
    if (!t) t = el.getAttribute('aria-label') || '';
    if (!t && el.getAttribute('aria-labelledby'))
      t = el.getAttribute('aria-labelledby').split(' ').map(x => document.getElementById(x)?.innerText || '').join(' ');
    if (!t) { let box = el.parentElement;
      for (let k = 0; k < 4 && box && !t; k++, box = box.parentElement) {
        const l = box.querySelector('label, legend, .label, [class*=label], [class*=question]'); if (l) t = l.innerText; } }
    return clean(t || el.placeholder || el.name || el.id);
  };
  const required = el => el.required || el.getAttribute('aria-required') === 'true' ||
    /\*/.test(el.closest('label, .field, .form-group, fieldset, div')?.innerText?.slice(0, 200) || '');
  for (const el of document.querySelectorAll('input, select, textarea')) {
    const type = (el.tagName === 'INPUT' ? (el.type || 'text') : el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(type)) continue;
    if (el.disabled || el.readOnly) continue;
    if (type !== 'file' && type !== 'checkbox' && type !== 'radio' && !visible(el)) continue;
    if (type === 'radio') {
      const key = el.name || labelOf(el);
      if (!groups[key]) {
        const fs = el.closest('fieldset, [role=radiogroup], .field, .form-group');
        const legend = fs?.querySelector('legend, label, .label')?.innerText || key;
        groups[key] = { id: 'jh' + (i++), kind: 'radio', label: clean(legend), required: required(el), options: [] };
        out.push(groups[key]);
      }
      const g = groups[key]; el.setAttribute('data-jh', g.id + '_' + g.options.length);
      g.options.push(labelOf(el)); continue;
    }
    const id = 'jh' + (i++); el.setAttribute('data-jh', id);
    const f = { id, kind: type, label: labelOf(el), name: el.name || '', required: required(el),
                value: type === 'checkbox' ? el.checked : (el.value || '') };
    if (type === 'select' || type === 'select-one' || type === 'select-multiple') {
      f.kind = 'select'; f.options = [...el.options].map(o => clean(o.text)).filter(Boolean).slice(0, 80);
    }
    if (el.getAttribute('role') === 'combobox' || el.getAttribute('aria-autocomplete')) f.kind = 'combobox';
    if (type === 'file') f.accept = el.accept || '';
    out.push(f);
  }
  return out;
}
"""

BUTTONS_JS = r"""
() => [...document.querySelectorAll('button, input[type=submit], a[role=button], [role=button]')]
  .filter(b => { const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !b.disabled; })
  .map((b, i) => { b.setAttribute('data-jh-btn', String(i));
     return { i, text: (b.innerText || b.value || b.getAttribute('aria-label') || '').trim().slice(0, 80),
              type: b.type || '', inForm: !!b.closest('form'),
              cookie: !!b.closest('[id*=cookie i],[class*=cookie i],[id*=consent i],[class*=consent i],[id*=didomi i],[id*=onetrust i],[class*=cmp i]') }; })
"""

UNKNOWN, SKIP, CV, LETTER = "__UNKNOWN__", "__SKIP__", "__CV__", "__LETTER__"


@dataclass
class FillResult:
    filled: int = 0
    files: int = 0            # CV / lettre réellement joints
    email: bool = False       # adresse e-mail saisie
    blocking: list[str] = field(default_factory=list)   # questions obligatoires sans réponse honnête
    answers: dict = field(default_factory=dict)


def facts(job: Job) -> dict:
    c, p = Contact(), profile()
    ident = p["identity"]
    fa = p.get("form_answers", {})
    return {
        "first_name": ident["first_name"], "last_name": ident["last_name"],
        "full_name": f"{ident['first_name']} {ident['last_name']}", "email": c.email, "phone": c.phone,
        "address": c.address, "postal_code": c.postal_code, "city": c.city, "country": "Suisse / Switzerland",
        "birth_date": c.birth_date, "linkedin": "https://www." + ident["linkedin"],
        "github": "https://" + ident["github"], "portfolio": "https://" + ident["portfolio"],
        "nationality": "Française / French", **fa,
        "languages": ", ".join(p["languages"]["en"]),
        "education": p["education"][0]["en"],
        "current_job": "Currency exchange agent, Helvetic Exchange (Geneva Airport), while looking for a data role",
        "why_this_job": job.analysis.get("why_us", ""),
    }


RULES = [  # (regex sur le libellé/nom, clé dans facts)
    (r"confirm.*e-?mail|e-?mail.*confirm|répét", "email"),
    (r"first ?name|given name|pr[ée]nom|vorname", "first_name"),
    (r"last ?name|family name|surname|nom de famille|nachname|^nom$|^name \(last\)", "last_name"),
    (r"full ?name|nom complet|^name$|^your name$|vollständiger name", "full_name"),
    (r"e-?mail|courriel", "email"),
    (r"phone|t[ée]l[ée]phone|mobile|telefon|handy|natel", "phone"),
    (r"linkedin", "linkedin"),
    (r"github", "github"),
    (r"portfolio|website|site web|personal site|homepage", "portfolio"),
    (r"postal|zip|npa|plz|code postal", "postal_code"),
    (r"\bcity\b|ville|localit|\bort\b|wohnort", "city"),
    (r"address|adresse|street|\brue\b|strasse", "address"),
    (r"salary|salaire|pr[ée]tention|gehalt|lohn", "salary_expectation_chf"),
    (r"notice|préavis|disponibilit|availability|start date|date de début|kündigungsfrist", "notice_period"),
    (r"work permit|permis|authori[sz]ed to work|arbeitsbewilligung|aufenthalt", "work_permit"),
]


def _rule_value(f: dict, data: dict) -> str | None:
    text = f"{f['label']} {f.get('name', '')}".lower()
    if f["kind"] == "file":
        if re.search(r"cover|lettre|motivation|anschreiben|motivationsschreiben", text):
            return LETTER
        if re.search(r"resume|résumé|\bcv\b|curriculum|lebenslauf|upload|fichier|file|document|pièce", text):
            return CV
        return None
    if f["kind"] == "password":
        return env("ATS_PASSWORD") or UNKNOWN
    if f["kind"] in ("email",):
        return data["email"]
    if f["kind"] == "tel":
        return data["phone"]
    if f["kind"] in ("checkbox", "radio", "select"):
        return None
    for pattern, key in RULES:
        if re.search(pattern, text):
            return data.get(key) or None
    return None


SYSTEM = """Tu remplis un formulaire de candidature pour Lyes Toumi. Règle absolue : tu ne mens jamais.
Tu réponds uniquement à partir des faits fournis. Si une question obligatoire ne peut pas être
répondue honnêtement avec ces faits, réponds "__UNKNOWN__". Pour un champ facultatif sans réponse,
réponds "__SKIP__"."""

PROMPT = """## Faits sur le candidat
{facts}

## Offre
{title} · {company}

## Champs à remplir
{fields}

Consignes :
- select / radio : recopie EXACTEMENT une des options proposées.
- checkbox : "yes" ou "no". Consentement à la protection des données ou aux conditions de la
  candidature : "yes". Newsletter, marketing, alertes emploi : "no".
- Questions de diversité facultatives : l'option « préfère ne pas répondre » si elle existe, sinon "__SKIP__".
- Autorisé à travailler en Suisse : oui (permis B). Besoin d'un sponsoring de visa : non.
- Années d'expérience : 3 (alternance). Ne surestime jamais un niveau.
- Question ouverte de motivation : 2 à 3 phrases simples, sans formule creuse, basées sur why_this_job.
- « Comment avez-vous connu l'offre » : une option du type site d'emploi / job board / internet.

Renvoie un objet JSON {{"<id>": "<valeur>"}} pour chaque champ."""


def extract(frame) -> list[dict]:
    try:
        return frame.evaluate(EXTRACT_JS)
    except Exception:
        return []


def best_frame(page):
    """Le formulaire est parfois dans une iframe (ex. Greenhouse intégré au site de l'entreprise)."""
    best, best_n = page.main_frame, len(extract(page.main_frame))
    for fr in page.frames[1:]:
        n = len(extract(fr))
        if n > best_n:
            best, best_n = fr, n
    return best


def plan(fields: list[dict], job: Job) -> dict:
    data = facts(job)
    answers, todo = {}, []
    for f in fields:
        if f["kind"] not in ("file", "checkbox") and f.get("value") and f["kind"] != "select":
            continue  # déjà rempli
        value = _rule_value(f, data)
        if value is not None:
            answers[f["id"]] = value
        else:
            todo.append(f)
    if todo:
        if not llm.available():
            for f in todo:
                answers[f["id"]] = UNKNOWN if f["required"] else SKIP
        else:
            lines = []
            for f in todo:
                opts = f" options={f['options']}" if f.get("options") else ""
                lines.append(f"- id={f['id']} type={f['kind']} obligatoire={f['required']} libellé=\"{f['label']}\"{opts}")
            facts_txt = "\n".join(f"{k}: {v}" for k, v in data.items() if v)
            result = llm.complete_json(PROMPT.format(facts=facts_txt, title=job.title, company=job.company,
                                                     fields="\n".join(lines)), system=SYSTEM, max_tokens=1500)
            for f in todo:
                answers[f["id"]] = str(result.get(f["id"], UNKNOWN if f["required"] else SKIP))
    return answers


def _match_option(options: list[str], value: str) -> int | None:
    v = value.strip().lower()
    for i, o in enumerate(options):
        if o.strip().lower() == v:
            return i
    for i, o in enumerate(options):
        if v and (v in o.lower() or o.lower() in v):
            return i
    return None


def fill(frame, fields: list[dict], answers: dict, files: dict[str, str]) -> FillResult:
    res = FillResult(answers=answers)
    by_id = {f["id"]: f for f in fields}
    for fid, value in answers.items():
        f = by_id.get(fid)
        if not f:
            continue
        if value == UNKNOWN:
            if f["required"]:
                res.blocking.append(f["label"])
            continue
        if value == SKIP or value is None:
            continue
        try:
            el = frame.locator(f'[data-jh="{fid}"]')
            kind = f["kind"]
            if kind == "file":
                path = files.get("letter" if value == LETTER else "cv")
                if path:
                    el.set_input_files(path)
                    res.files += 1
            elif kind == "checkbox":
                want = str(value).lower() in ("yes", "true", "oui", "1", "ja")
                if want != bool(f.get("value")):
                    try:
                        el.set_checked(want, timeout=3000)
                    except Exception:
                        el.click(force=True, timeout=3000)
            elif kind == "radio":
                idx = _match_option(f.get("options", []), str(value))
                if idx is None:
                    if f["required"]:
                        res.blocking.append(f["label"])
                    continue
                opt = frame.locator(f'[data-jh="{fid}_{idx}"]')
                try:
                    opt.check(timeout=3000)
                except Exception:
                    opt.click(force=True, timeout=3000)
            elif kind == "select":
                idx = _match_option(f.get("options", []), str(value))
                if idx is None:
                    if f["required"]:
                        res.blocking.append(f["label"])
                    continue
                el.select_option(label=f["options"][idx], timeout=3000)
            elif kind == "combobox":
                el.fill(str(value), timeout=3000)
                frame.wait_for_timeout(700)
                el.press("ArrowDown")
                el.press("Enter")
            else:
                el.fill(str(value), timeout=3000)
                if kind == "email" or "@" in str(value):
                    res.email = True
            res.filled += 1
        except Exception as exc:
            if f["required"]:
                res.blocking.append(f"{f['label']} ({type(exc).__name__})")
    return res


def buttons(frame) -> list[dict]:
    try:
        return frame.evaluate(BUTTONS_JS)
    except Exception:
        return []


def invalid_fields(frame) -> list[str]:
    try:
        return frame.evaluate(r"""() => [...document.querySelectorAll('[aria-invalid=true], :invalid')]
            .filter(e => e.tagName !== 'FORM' && e.tagName !== 'FIELDSET').map(e => e.getAttribute('data-jh') || e.name || e.id)
            .filter(Boolean).slice(0, 10)""")
    except Exception:
        return []
