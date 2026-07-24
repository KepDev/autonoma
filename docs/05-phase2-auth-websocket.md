# Autonoma — Phase 2 (incrément 2) · Auth/RBAC + WebSocket live

## Livré
1. **Auth / RBAC (JWT)**
   - `core/security.py` : hash **bcrypt** (lib native, pas passlib) + JWT (jose).
   - `core/deps.py` : `get_current_user` (Bearer) + `require_role(...)`.
   - `api/auth.py` : `POST /auth/register` (crée une org + 1er user = **admin**),
     `POST /auth/login`, `GET /auth/me`.
   - **Runs protégés & scopés** : chaque run porte `user_id` ; un user ne voit que ses runs
     (`GET /runs/{id}` renvoie 404 si non-propriétaire et non-admin).
2. **WebSocket live**
   - `api/ws.py` : `GET /ws/runs/{id}?token=...` relaie le canal Redis `autonoma:run:<id>`.
   - Le **worker publie** chaque step + les changements de statut (`on_step` threadé dans la
     boucle -> `redis.publish`). Auth WS via query param `token` (les navigateurs ne peuvent
     pas poser d'en-tête Authorization sur un WebSocket).
3. **UI web** : login/register, création de run, et **stream live** des steps via WebSocket.

## Tests réels
- **Auth/RBAC** (ASGI + SQLite) — 10/10 : 401 sans token, register, login bon/mauvais mdp,
  `me` = admin, création run, **scoping** (A voit 1 run, B voit 0), doublon 409, token invalide 401.
- **WebSocket** (Starlette TestClient + fakeredis pub/sub) : token invalide => socket fermée ;
  propriétaire => reçoit l'event publié. **PASSED**.
- **Agent v2** (Ollama + Playwright) rejoué après ajout de `on_step` : **PASSED**, aucune régression.

## Notes techniques
- passlib 1.7.4 est incompatible avec bcrypt 5.x (bug `detect_wrap_bug`) -> on utilise la lib
  `bcrypt` directement (tronque à 72 octets, la limite bcrypt).
- `EmailStr` exige `email-validator` (ajouté aux requirements).

## Reste de la Phase 2 (incrément 3, à valider)
- **Alembic** (remplacer `create_all`).
- **Upload preuves vers R2/S3** + URLs signées (nécessite tes clés R2).
- **Human-approval** sur actions risquées + **findings** (bugs structurés) dans le rapport.
- Run réel **end-to-end docker-compose** (worker -> Postgres) une fois Docker démarré.
