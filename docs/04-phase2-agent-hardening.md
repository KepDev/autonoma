# Autonoma — Phase 2 (incrément 1) · Durcissement agent + preuves

## Livré
1. **Provider Claude** (`providers/claude.py`) — Anthropic Messages API via httpx, branché
   dans la factory (`LLM_PROVIDER=claude`, `ANTHROPIC_MODEL`, `ANTHROPIC_API_KEY`).
2. **Grounding accessibilité** — `browser.read()` renvoie désormais un snapshot
   d'accessibilité (`role: name` des éléments interactifs) + le texte, pour que le LLM
   raisonne sur la structure réelle plutôt que sur des pixels.
3. **Clic robuste** — `browser.click()` tente un sélecteur CSS puis retombe sur le texte visible.
4. **Retries par step** — l'executor rejoue une étape en échec (borné par `max_retries`).
5. **Preuves** — vidéo de session (`.webm`) + capture d'écran par step, stockées dans
   `artifacts/<run_id>/`. Persistées : `runs.video_path`, `run_steps.screenshot`.
   L'API `GET /runs/{id}` les expose.

## Tests réels (Ollama local qwen3:1.7b + Playwright)
- **Agent v2** sur `https://example.com` → plan→navigate→read→assert, verdict **PASSED**,
  3 captures + 1 vidéo générées et vérifiées sur disque.
- **Provider Claude** (httpx mocké) → requête bien formée (x-api-key, anthropic-version,
  system) et parsing de la réponse → **PASSED**.
- **API** (SQLite + Redis stubbé) avec le nouveau schéma (video_path/screenshot) → **PASSED**.

## Reste de la Phase 2 (prochain incrément, à valider)
- **WebSocket live** : diffuser les steps en temps réel au dashboard + replay vidéo dans l'UI.
- **Auth / RBAC** : JWT, orgs/membres, endpoints protégés.
- **Migrations Alembic** (remplacer `create_all`).
- **Upload preuves vers R2/S3** (au lieu du disque local) + URLs signées.
- **Human-approval** sur actions risquées + **findings** (bugs structurés) dans le rapport.
