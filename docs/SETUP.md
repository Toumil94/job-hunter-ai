# Mise en place (≈ 30 minutes, faisable depuis un téléphone)

Tout est gratuit. Chaque étape ajoute un secret dans GitHub :
**dépôt > Settings > Secrets and variables > Actions > New repository secret**.

Les secrets déjà présents depuis la v1 sont réutilisés tels quels : `GROQ_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `JOOBLE_API_KEY`, `EMAIL_SENDER`, `EMAIL_APP_PASSWORD`, `EMAIL_RECIPIENT`.
Avec eux seuls, les agents tournent déjà (base dans le cache GitHub, rapport par e-mail). Les étapes ci-dessous ajoutent le dashboard, Telegram et l'envoi réel.

## 1. Telegram : les notifications sur ton téléphone (5 min)

1. Dans Telegram, écris à **@BotFather** : `/newbot`, choisis un nom. Il te donne un token.
2. Écris un message quelconque à ton nouveau bot (sinon il ne peut pas t'écrire).
3. Écris à **@userinfobot** : il te donne ton identifiant (un nombre).
4. Secrets : `TELEGRAM_BOT_TOKEN` = le token, `TELEGRAM_CHAT_ID` = le nombre.

## 2. Supabase : la base de suivi (10 min)

1. Crée un compte sur supabase.com, puis **New project** (région Zurich ou Frankfurt).
2. **SQL Editor > New query** : colle le contenu de [`db/schema.sql`](../db/schema.sql), puis **Run**.
3. **Project Settings > API** : copie l'URL du projet et la clé **service_role**.
4. Secrets : `SUPABASE_URL` et `SUPABASE_SERVICE_KEY`.

La clé service_role donne tous les droits : elle ne va que dans les secrets GitHub et Streamlit, jamais dans le code.

## 3. Dashboard sur le téléphone (5 min)

1. Va sur share.streamlit.io, connecte GitHub, **Create app**.
2. Dépôt `Toumil94/job-hunter-ai`, branche `main`, fichier `dashboard/app.py`.
3. **Advanced settings > Secrets** :
   ```toml
   SUPABASE_URL = "https://xxxx.supabase.co"
   SUPABASE_SERVICE_KEY = "..."
   DASHBOARD_PASSWORD = "un mot de passe à toi"
   ```
4. Ajoute l'adresse obtenue à l'écran d'accueil du téléphone.
5. Dans GitHub, **Variables** (onglet à côté de Secrets) : `DASHBOARD_URL` = cette adresse. Le point du jour contiendra le lien.

## 4. Tes coordonnées et ta photo (5 min)

Secrets : `CANDIDATE_EMAIL`, `CANDIDATE_PHONE`, `CANDIDATE_ADDRESS`, `CANDIDATE_POSTAL_CODE`, `CANDIDATE_CITY`.

Photo : une photo JPEG recadrée en portrait, environ 300 × 370 pixels, de moins de 30 Ko. Convertis-la en base64 sur ton ordinateur (évite les sites en ligne pour une photo d'identité) :

- Windows (PowerShell) : `[Convert]::ToBase64String([IO.File]::ReadAllBytes("photo.jpg")) | Set-Clipboard`
- Mac / Linux : `base64 -i photo.jpg | tr -d '\n'`

Colle la longue chaîne obtenue dans le secret `CANDIDATE_PHOTO_B64`.

## 5. Gmail (si ce n'est pas déjà fait)

`EMAIL_APP_PASSWORD` est un **mot de passe d'application** Google (Compte Google > Sécurité > Validation en deux étapes > Mots de passe des applications), pas ton mot de passe Gmail. Il sert à envoyer les candidatures par e-mail, lire les réponses des recruteurs et récupérer les codes de vérification.

## 6. Facultatif

- `GEMINI_API_KEY` (aistudio.google.com) : prend le relais quand le quota gratuit de Groq est atteint.
- `ATS_PASSWORD` : un mot de passe **dédié**, utilisé seulement pour créer tes comptes candidat sur les sites carrières qui l'exigent. Ne réutilise pas un mot de passe existant.

## 7. Premier lancement

1. Onglet **Actions > Job Hunter agents > Run workflow**, commande `check` : tout doit être ✅ sauf le facultatif.
2. Relance avec `run`. Quelques minutes plus tard, tu reçois le point du jour et, pour chaque offre retenue, la capture du formulaire rempli (rien n'est envoyé).
3. Regarde 2 ou 3 jours de captures, de CV et de lettres dans le dashboard. Si ça te va :
   **Variables > New repository variable** : `APPLY_MODE` = `live`.

Les dossiers préparés en simulation restent « Dossier prêt » : bouton **Postuler** dans le dashboard pour que le Postulant les envoie au passage suivant.

## Régler la recherche

- Rôles, villes, entreprises suivies : [`config/settings.yaml`](../config/settings.yaml) (`search`).
- Seuil pour postuler (75 par défaut), quota par jour, liste noire : `analysis` et `apply`.
- Ton parcours, tes compétences, tes réponses types aux formulaires (prétentions salariales incluses) : [`config/profile.yaml`](../config/profile.yaml). C'est la seule source que le Rédacteur a le droit d'utiliser.
