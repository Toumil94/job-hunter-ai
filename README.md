# Job Hunter AI

Une équipe de six agents qui fait la partie répétitive de ma recherche d'emploi en Suisse romande : trouver les offres, les trier, adapter le CV et la lettre, postuler, suivre les réponses et relancer. Tout tourne seul chaque matin sur GitHub Actions, gratuitement, et je suis le résultat sur mon téléphone.

> *EN: A team of six Python agents that runs my job search every day: it collects data/BI/AI offers in Western Switzerland, scores them with a free LLM, tailors an ATS-friendly CV and cover letter without inventing anything, fills in the application form (reading verification codes from Gmail when needed), tracks every application in Supabase and follows up. Free stack, runs on GitHub Actions.*

![Dashboard](docs/img/dashboard.png)

## Pourquoi

Postuler correctement prend 30 à 45 minutes par offre : relire l'annonce, adapter le CV, écrire une lettre, remplir un formulaire qui redemande tout ce qui est déjà dans le CV. Avec un travail à côté, je n'avais plus ce temps. La v1 de ce projet triait les offres ; la v2 va jusqu'à l'envoi.

## L'équipe

```mermaid
flowchart LR
    S[1 · Scout<br/>Adzuna, Jooble,<br/>pages carrières] --> A[2 · Analyste<br/>filtre + score IA]
    A --> T[(3 · Tracker<br/>Supabase)]
    A -->|score ≥ 75| W[4 · Rédacteur<br/>CV ATS + lettre]
    W --> P[5 · Postulant<br/>formulaire ou e-mail]
    P -->|vérification| G[Gmail]
    P --> T
    G --> R[6 · Relanceur<br/>réponses + relances]
    R --> T
    T --> D[Dashboard<br/>Streamlit]
    T --> N[Telegram<br/>sur le téléphone]
```

| Agent | Ce qu'il fait | Code |
|---|---|---|
| **1 · Scout** | Interroge chaque matin Adzuna, Jooble et les pages carrières Greenhouse, Lever et SmartRecruiters. Garde la zone Genève–Vaud, dédoublonne, enregistre les nouvelles offres. | [`agents/scout.py`](jobhunter/agents/scout.py) |
| **2 · Analyste** | Écarte sans IA ce qui est hors cible (senior, 5+ ans, allemand exigé), puis fait noter le reste sur 100 par un LLM : compétences qui collent, manques, mots-clés ATS, angle à prendre. | [`agents/analyst.py`](jobhunter/agents/analyst.py) |
| **3 · Tracker** | Tient la base de suivi (offre → postulé → relancé → entretien / refus) et envoie le point du jour sur Telegram. | [`store.py`](jobhunter/store.py), [`agents/tracker.py`](jobhunter/agents/tracker.py) |
| **4 · Rédacteur** | Construit un CV au format suisse, avec photo, réordonné et reformulé pour l'offre, et une lettre de motivation. En PDF texte, lisible par les ATS. | [`agents/writer.py`](jobhunter/agents/writer.py) |
| **5 · Postulant** | Suit le lien jusqu'au vrai formulaire, le remplit, joint CV et lettre, et lit le code de vérification dans Gmail si le site en envoie un. Si l'annonce donne une adresse e-mail, il postule par e-mail. | [`agents/applier/`](jobhunter/agents/applier) |
| **6 · Relanceur** | Lit Gmail toutes les 2 h, reconnaît accusés de réception, refus et invitations, met le statut à jour. Relance à J+7 et J+14, classe « sans réponse » à J+30. | [`agents/followup.py`](jobhunter/agents/followup.py) |

## Ce qui l'empêche de faire n'importe quoi

- **Zéro invention.** Le CV et la lettre ne peuvent citer que ce qui est dans [`config/profile.yaml`](config/profile.yaml). Chaque texte généré est contrôlé : une techno absente du profil, un chiffre qui n'existe nulle part ou une tournure typique d'IA (« passionné », « leverage », tiret long…) et il est refusé. Après deux refus, l'agent reprend mon texte d'origine.
- **Pas de mensonge dans les formulaires.** Une question obligatoire sans réponse honnête dans le profil arrête la candidature, et elle m'arrive sur Telegram.
- **Pas de contournement.** Un CAPTCHA visible, une connexion LinkedIn ou Indeed : le Postulant s'arrête et m'envoie le lien, la capture, le CV et la lettre pour finir en deux minutes depuis mon téléphone.
- **Pas de spam.** 8 candidatures par jour au maximum, une seule par entreprise sur 30 jours, liste noire, et un bouton pause dans le dashboard.
- **Mode simulation par défaut.** En `dry_run`, tout est préparé et le formulaire est rempli, mais le clic final n'est pas fait : je vois la capture avant de passer en `live`.
- **Données personnelles hors du dépôt.** Téléphone, adresse, photo et clés sont des secrets GitHub. La base est privée (Supabase avec RLS, ou cache GitHub Actions).
- **Sources officielles.** Uniquement des API publiques : pas de scraping de LinkedIn, Indeed ou jobs.ch.

## Limites connues

Le remplissage de formulaires marche bien sur les formulaires simples (Greenhouse, Lever, SmartRecruiters, Workable, formulaires de sites d'entreprise, candidatures par e-mail). Les portails qui imposent un compte et plusieurs pages (Workday, SuccessFactors) ne passent pas toujours : dans ce cas la candidature arrive en « À finir par toi » avec tout ce qu'il faut. Les sites changent souvent, donc le taux d'envoi automatique varie d'une semaine à l'autre.

## Lancer le projet

Mise en place pas à pas, faisable depuis un téléphone : **[docs/SETUP.md](docs/SETUP.md)**.

En local :

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium
cp .env.example .env          # au minimum GROQ_API_KEY + ADZUNA
python -m jobhunter check     # ce qui est configuré
python -m jobhunter run       # cycle complet (en simulation par défaut)
pytest                        # 16 tests, dont un vrai formulaire rempli dans Chromium
```

Pour voir le dashboard sans aucune clé, avec des offres fictives :

```bash
JOBHUNTER_DATA_DIR=/tmp/demo python scripts/demo_data.py
JOBHUNTER_DATA_DIR=/tmp/demo streamlit run dashboard/app.py
```

| Commande | Rôle |
|---|---|
| `python -m jobhunter run` | Cycle quotidien : scout → analyse → candidatures → boîte mail → relances → point du jour |
| `python -m jobhunter apply --id <id>` | Postuler à une offre précise |
| `python -m jobhunter write --id <id>` | Générer seulement le CV et la lettre |
| `python -m jobhunter inbox` | Lire les réponses dans Gmail |
| `python -m jobhunter digest` | Récapitulatif du jour |

## Stack

Python 3.12 · Playwright · LLM gratuits (Groq, repli Gemini) · Supabase (Postgres + stockage) · Streamlit · Jinja2 (CV en HTML → PDF) · Gmail IMAP/SMTP · Telegram Bot API · GitHub Actions · pytest, ruff

L'ancienne version (tri des offres + rapport e-mail) reste consultable dans l'historique : [commit `d5318ae`](https://github.com/Toumil94/job-hunter-ai/tree/d5318ae).

## Auteur

**Lyes Toumi**, ingénieur data à Genève. [Portfolio](https://toumilyes.netlify.app) · [LinkedIn](https://www.linkedin.com/in/lyes-toumi/)

Licence MIT : réutilisable pour ta propre recherche, il suffit de remplacer `config/profile.yaml`.
