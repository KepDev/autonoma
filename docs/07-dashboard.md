# Autonoma — Console de pilotage (dashboard)

Interface web servie **directement par l'API** (`GET /`), donc utilisable immédiatement
sur le stack Docker sans build front séparé.

## Accès
`docker compose up` puis ouvre **http://localhost:8000/** → login/register (JWT stocké
en localStorage).

## Fonctionnalités
- **Créer un run** en langage naturel + toggle *auto-approve* (actions risquées).
- **Liste des runs** avec recherche (prompt) et filtre par statut, badges colorés.
- **Détail d'un run** :
  - **Timeline** : chaque step (action/statut/detail), son **log** (observation) et sa
    **capture** (miniature → lightbox plein écran).
  - **Findings** : bugs structurés colorés par sévérité.
  - **Video** : lecteur de replay de la session.
  - **Report** : rapport Markdown généré + téléchargement `.md`.
  - **LIVE** : flux WebSocket temps réel des steps/verdict pendant l'exécution.
  - **Approuver & relancer** un run bloqué.

## Backend associé
- `GET /` sert `app/static/dashboard.html`.
- `GET /runs/{id}/video?token=` et `GET /runs/{id}/steps/{idx}/image?token=` :
  servent les preuves (auth par token en query car `<img>`/`<video>` ne peuvent pas
  envoyer d'en-tête). Ownership-scoped + anti-path-traversal.
- Preuves dans un **volume partagé** `../artifacts:/artifacts` monté par l'agent (écriture)
  et l'API (lecture) ; refs stockées en clés relatives (ou `s3://…` si R2 configuré).

## Note
Le placeholder `apps/web` (Next.js) est superseded par ce dashboard servi par l'API pour
l'usage immédiat ; il reste pour une future version front découplée.
