# Autonoma — Phase 2 (incrément 3) · Alembic + preuves S3/R2 + human-approval

## Livré
1. **Migrations Alembic** (`services/api/alembic/`) — env async ciblant `Base.metadata`,
   migration initiale auto-générée (6 tables). `alembic upgrade head` remplace `create_all`
   en prod (`create_all` reste pour le confort dev).
2. **Stockage des preuves S3/R2** (`agent/storage.py`) — abstraction `local` (défaut) /
   `S3Storage` (boto3, compatible R2, endpoint configurable) avec **URLs présignées**.
   Le worker uploade vidéo + captures et stocke la référence en base. Bascule automatique
   sur S3 dès que `S3_BUCKET`/`S3_ACCESS_KEY`/`S3_SECRET_KEY` sont présents.
3. **Human-approval (safe-by-default)** (`agent/risk.py`) — les steps risqués (paiement,
   suppression, commande…) sont **bloqués** sauf run approuvé. `POST /runs/{id}/approve`
   ré-exécute avec approbation ; `auto_approve` à la création.
4. **Findings structurés** — table `findings` (severity/type/message/step lié + capture) :
   `step_error` (échec) et `approval_required` (bloqué). Exposés par `GET /runs/{id}`.
5. **RBAC durci** — l'accès admin aux runs est **scopé à son org** (plus global).

## Tests réels
- **Alembic** : autogenerate + `upgrade head` sur base neuve -> 6 tables créées. **PASSED**.
- **Storage (moto S3)** : upload dans le bucket mocké, objet relu, URL présignée. **PASSED**.
- **Human-approval + findings** (faux navigateur, déterministe) 6/6 : risqué bloqué si non
  approuvé + finding `approval_required`, step en erreur + finding `step_error`, risqué
  exécuté si approuvé, pas de finding d'approbation si approuvé. **PASSED**.
- **API inc.3** 4/4 : `approved`, `findings`, `POST /approve`, run d'autrui -> **404**
  (faille RBAC trouvée par le test — admin était global — puis corrigée en org-scoped).
- Régressions auth (10/10) et WebSocket : **PASSED**.

## Reste (incrément 4 / durcissement)
- Run réel **end-to-end docker-compose** (worker->Postgres->S3) une fois Docker démarré.
- Vraie **pause/reprise** asynchrone pour l'approbation (aujourd'hui : blocage + ré-exécution).
- Provider OpenAI/Gemini, vision fallback, memory long terme par projet.
