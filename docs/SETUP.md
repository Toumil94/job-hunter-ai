# Mise en place

Bonne nouvelle : avec les secrets déjà présents depuis la v1, **tout fonctionne sans rien ajouter**.

| Secret GitHub (déjà là) | Sert à |
|---|---|
| `GROQ_API_KEY` | l'IA gratuite (note des offres, CV, lettres, formulaires) |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `JOOBLE_API_KEY` | la recherche d'offres |
| `EMAIL_SENDER`, `EMAIL_APP_PASSWORD`, `EMAIL_RECIPIENT` | envoyer les candidatures, lire les réponses et les codes, t'envoyer le point du jour, et chiffrer ton suivi |

Coordonnées et photo : elles viennent de la section `contact` de [`config/profile.yaml`](../config/profile.yaml) (les mêmes que sur ton CV public). Un secret `CANDIDATE_PHONE`, `CANDIDATE_ADDRESS`… les remplace si besoin.

## Au quotidien

1. Chaque matin vers 6 h 40, tu reçois un e-mail **[Job Hunter] Point du jour**.
2. Le lien **Ouvrir mon suivi** ouvre ton dashboard privé. Ouvre-le une fois sur ton téléphone : il garde la clé. Astuce : « Ajouter à l'écran d'accueil ».
3. Quand le Postulant bloque, tu reçois **[Job Hunter] À finir : …** avec le lien, ton CV et ta lettre en pièces jointes.
4. Pour piloter, envoie-toi un e-mail dont l'objet est une commande (les boutons du suivi le préparent pour toi) :

| Objet | Effet |
|---|---|
| `JH pause` / `JH reprise` | arrête / relance toute l'équipe |
| `JH postuler <id>` | le Postulant s'en occupe au prochain passage |
| `JH ecarter <id>` | l'offre est mise de côté |
| `JH postule <id>` | tu as postulé toi-même : le suivi et les relances démarrent |
| `JH entretien <id>` / `JH refus <id>` | met le statut à jour |

## Passer en envoi réel

Les agents démarrent en **simulation** : ils remplissent tout mais ne cliquent pas sur « Envoyer ». Après 2 ou 3 jours, si les CV, lettres et captures te conviennent :

GitHub > dépôt **job-hunter-ai** > Settings > Secrets and variables > Actions > onglet **Variables** > New repository variable : `APPLY_MODE` = `live`.

Les dossiers déjà prêts : bouton **Faire postuler** dans le suivi.

## Offres V.I.E / V.I.A (Business France)

Les agents n'ont pas d'accès direct à la base de Business France. Ils lisent tes **alertes e-mail** :

1. Sur mon-vie-via.businessfrance.fr, connecte-toi et lance une recherche : pays **Suisse**, métiers data / informatique / gestion.
2. Enregistre-la comme **alerte** (réception par e-mail).
3. C'est tout : chaque matin, le Scout lit ces e-mails, ouvre les offres et les fait noter. Celles qui sont retenues arrivent dans « À finir toi-même » avec CV et lettre, car la candidature se fait depuis ton espace Business France.

## Facultatif

- `GEMINI_API_KEY` (aistudio.google.com) : prend le relais quand le quota gratuit de Groq est atteint.
- `ATS_PASSWORD` : mot de passe **dédié** pour créer tes comptes candidat sur les sites carrières qui l'exigent.
- `NTFY_TOPIC` : notifications push instantanées avec l'appli gratuite ntfy (aucun compte : tu t'abonnes à un nom de sujet difficile à deviner).
- `DASHBOARD_KEY` : une clé de chiffrement dédiée (sinon elle est dérivée de `EMAIL_APP_PASSWORD`).

## Régler la recherche

- Rôles, villes, entreprises suivies : [`config/settings.yaml`](../config/settings.yaml) (`search`).
- Seuil pour postuler (75 par défaut), quota par jour, liste noire : `analysis` et `apply`.
- Ton parcours, tes compétences, tes réponses types aux formulaires (prétentions salariales incluses) : [`config/profile.yaml`](../config/profile.yaml). C'est la seule source que le Rédacteur a le droit d'utiliser.
