# Autonoma

> Agent IA autonome qui reçoit une instruction en langage naturel, planifie, observe un
> environnement informatique, agit (clic / clavier / navigateur / fichiers), vérifie le
> résultat et produit un **rapport + preuves**.

**Positionnement** : *Autonomous AI QA Engineer* — exécute des parcours et du testing
exploratoire sur des applications web, trouve les bugs, génère des preuves (vidéo,
captures, logs), avec intégration UnifyQA / Jira / Azure DevOps / CI.

## État
- [x] Étape 1 — Analyse marché & positionnement → `docs/01-market-and-positioning.md`
- [x] Étape 1 — Architecture initiale → `docs/02-initial-architecture.md`
- [x] **Phase 1 — Scaffolding du repo** (ce commit) → `docs/03-phase1-scaffold.md`
- [ ] Phase 2 — MVP : vrai grounding DOM, preuves (vidéo/R2), auth/RBAC, WebSocket live, dashboard replay

## Structure
```
autonoma/
  apps/web/           # Next.js — créer un run + suivre le statut (placeholder)
  services/api/       # FastAPI — runs API, modèles, enqueue Redis
  services/agent/     # worker: Planner→Executor→Validator + Playwright
  infra/              # docker-compose (postgres, redis, api, agent)
  packages/shared/    # (à venir) types partagés
  docs/               # 01 marché · 02 archi · 03 phase 1
```

## Démarrage rapide
```bash
cp .env.example .env          # ajuste OLLAMA_BASE_URL / provider si besoin
make up                       # build + up: postgres, redis, api, agent
# dans un autre terminal :
make seed-run                 # crée un run de test
# ou l'UI :
cd apps/web && npm install && npm run dev   # http://localhost:3000
```
API : http://localhost:8000/health · http://localhost:8000/runs

## Tests & CI
17 tests (9 agent unit + 8 API integration). CI GitHub Actions (`.github/workflows/ci.yml`) sur push/PR — pour un repo PRIVE, active la facturation Actions (gratuit jusqu'a 2000 min/mois). Alternative 100% gratuite et locale : `make hooks` installe un hook pre-push qui lance les tests avant chaque push (aucune minute GitHub).
```bash
cd services/agent && pytest tests -q
cd services/api && pytest tests -q
```

## Stack
Next.js · FastAPI (Python) · PostgreSQL · Redis · **Playwright** (Computer Use) · Docker.
AI layer multi-provider : Ollama (défaut) / Claude / GPT / Gemini.

## Méthode
Construction **étape par étape** : chaque étape est expliquée, livrée, testable, puis
validée avant la suivante.
