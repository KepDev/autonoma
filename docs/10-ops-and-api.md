# Autonoma — Opérations & API (runs, annulation, rapports, durcissement)

Ajouts **rétro-compatibles** : aucun champ ni endpoint existant n'a changé (UnifyQA continue de
fonctionner sans modification). Seuls des champs optionnels et de nouveaux endpoints ont été ajoutés.

## Endpoints `/runs`

| Méthode | Route | Description |
|---|---|---|
| `GET` | `/runs?status=&q=&limit=&offset=` | Liste filtrée. `status` exact (`queued\|running\|passed\|failed\|error\|cancelled`), `q` = recherche insensible à la casse dans le prompt (`%` et `_` sont littéraux), `limit` 1–500 (défaut 100), `offset` ≥ 0. Le total (hors pagination) est dans l'en-tête **`X-Total-Count`** (exposé en CORS). |
| `GET` | `/runs/stats` | Agrégats **de l'utilisateur** : `total`, `by_status`, `finished`, `pass_rate` (% réussis parmi passed+failed+error, `null` si aucun), `avg_duration_s`, `last_7_days`. |
| `POST` | `/runs/{id}/cancel` | Voir « Annulation ». `409` si le run est déjà terminé. |
| `POST` | `/runs/{id}/rerun` | Clone prompt / `spec_steps` / projet / approbation dans un **nouveau** run `queued` (propriétaire = appelant) et l'enfile. |
| `DELETE` | `/runs/{id}` | Supprime run + étapes + constats (`204`) et, au mieux, le dossier d'artefacts local. `409` si `running`. |
| `GET` | `/runs/{id}/report?format=md\|json\|html` | Rapport partageable (prompt, statut, verdict, durée, tableau d'étapes, constats par sévérité, liens vers les preuves). Le HTML échappe tout contenu utilisateur et est servi avec une CSP restrictive. Les liens de preuves restent protégés (jeton requis). |

Accès : propriétaire du run, ou admin **de la même organisation** (jamais entre organisations → `404`).

`RunOut` (réponses de `POST /runs`, `GET /runs`, …) gagne des champs **optionnels** :
`created_at`, `started_at`, `finished_at`, `duration_s`, `steps_count`, `findings_count`
(`steps_count`/`findings_count` ne sont renseignés que par `GET /runs`). `GET /runs/{id}` ajoute
`created_at`, `started_at`, `finished_at`, `duration_s`, `cancel_requested`.

Validation : `CreateRun.prompt` est « strippé » puis doit faire 3–4000 caractères ;
`TestCaseIn.name` 1–300 caractères, `steps` ≤ 200 éléments (`422` sinon).

Les endpoints média/automation (`/video`, `/steps/{i}/image`, `/automation`, `/automation.zip`)
acceptent toujours `?token=` (nécessaire pour `<img>`/`<video>`) et **aussi** l'en-tête
`Authorization: Bearer` (le dashboard l'utilise pour l'aperçu et le zip, afin de garder le jeton hors des URLs).

## Annulation

1. `POST /runs/{id}/cancel` met `cancel_requested = true`.
2. Run **`queued`** : passe immédiatement à `cancelled` (verdict `Cancelled by user`, `finished_at` renseigné) ;
   le worker ignore ensuite le job.
3. Run **`running`** : le worker interroge `cancel_requested` (requête légère) **entre deux étapes**
   (boucle principale et boucle de récupération). Il s'arrête proprement, ferme le navigateur, conserve les étapes
   déjà exécutées et termine en `cancelled` / `Cancelled by user`, puis publie l'évènement `{"event":"status","status":"cancelled"}`.
   Une étape déjà en cours n'est pas interrompue : l'arrêt a lieu à la frontière suivante.
4. `POST /runs/{id}/approve` ré-enfile le run et remet `cancel_requested` à `false`.

Cycle de vie : `started_at` est posé quand le worker passe le run en `running` (et `finished_at` remis à `null`),
`finished_at` quand il atteint `passed|failed|error|cancelled`. `duration_s = finished_at - started_at`.

## Variables d'environnement ajoutées

| Variable | Défaut | Rôle |
|---|---|---|
| `CORS_ORIGINS` | `*` | Origines CORS autorisées, séparées par des virgules (ex. `https://app.example.com,https://qa.example.com`). `*` conserve le comportement historique. **À restreindre en production.** |
| `AUTH_RATE_LIMIT_PER_MIN` | `10` | Tentatives max par IP et par minute sur `/auth/login` et sur `/auth/register` (fenêtre glissante en mémoire, budget distinct par route). `0` désactive (utilisé par les tests). Réponse `429` + `Retry-After`. |
| `TRUST_PROXY_HEADERS` | `false` | Derrière un reverse proxy, utilise le dernier saut de `X-Forwarded-For` comme IP cliente. |

Au démarrage, l'API journalise un **WARNING** si `JWT_SECRET` vaut la valeur par défaut `change-me-in-prod`
(et si `CORS_ORIGINS` est `*`). Le limiteur est par processus : en multi-réplicas, ajoutez aussi une limite au proxy.

## Base de données & migrations

- Nouvelles colonnes `runs.started_at`, `runs.finished_at` (timestamptz, nullable) et `runs.cancel_requested` (bool, défaut `false`).
- `init_models()` **répare automatiquement** les bases existantes : après `create_all`, toute colonne du modèle absente
  du schéma réel est ajoutée par `ALTER TABLE … ADD COLUMN` (idempotent, PostgreSQL et SQLite). Les anciens déploiements
  n'ont donc rien à faire ; **l'API doit simplement être redémarrée avant le worker**, qui lit ces colonnes.
- Révision Alembic `c3f1a7d2e9b4` : ajoute ces colonnes (ainsi que `spec_steps`, `verify_*`, `autofix_*` que la révision initiale
  ne déclarait pas), uniquement si elles manquent.

## Dashboard

`/` : thème clair/sombre (bouton dans la barre du haut, mémorisé dans `localStorage`, par défaut selon
`prefers-color-scheme`), cartes de stats issues de `/runs/stats`, filtres serveur (statut + recherche) avec « Charger plus »,
actions par run (Annuler, Relancer, Supprimer avec confirmation, Exporter le rapport HTML — récupéré avec l'en-tête
`Authorization` puis ouvert en `blob:` — et téléchargement Markdown), raccourci Ctrl + Entrée, messages d'erreur en français.
Tout contenu dynamique est échappé (`h()` échappe aussi `'` et `` ` ``).
