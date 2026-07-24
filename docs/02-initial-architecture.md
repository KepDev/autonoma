# Autonoma — Étape 1 (suite) · Architecture technique initiale

Architecture SaaS scalable, mais **dimensionnée MVP** (pas de sur-ingénierie). Toutes les
briques ci-dessous sont proposées ; à valider avant scaffolding.

---

## 1. Vue d'ensemble

```
Utilisateur -> Frontend (Next.js): créer une tâche en langage naturel,
               dashboard runs, statut live, replay vidéo + timeline des steps
   | REST + WebSocket (steps live)
   v
API (FastAPI): auth / RBAC, projets, runs, secrets, enqueue run
   |                         \
   | Postgres (état)          Redis (queue + pub/sub live)
   v
Agent Orchestrator (worker Python):
   Planner -> Executor -> Validator -> Report
        | tool-calls
        v
   Computer Use Engine:
     - Browser: Playwright (session isolée)
     - Vision: capture + modèle vision (secours)
     - Tools: fichiers, HTTP, shell restreint
   | artefacts (vidéo, captures, logs)
   v
Object storage (S3 / Cloudflare R2)

AI Layer (abstraction multi-provider): Claude / GPT / Gemini / Ollama local
   -> appelée par Planner, Executor (grounding vision) et Validator.
```

---

## 2. Choix de stack (avec justification)

| Couche | Choix | Pourquoi |
|---|---|---|
| Frontend | **Next.js 15 + React + TS + Tailwind + TanStack Query + Zustand** | Cohérent avec UnifyQA/Caeli, SSR, rapide à livrer |
| API | **FastAPI (Python async) + SQLAlchemy + Pydantic v2** | Python obligatoire pour l'IA & Computer Use ; même stack que UnifyQA |
| Auth | **JWT + RBAC** (SSO/OIDC en enterprise) | Standard, réutilisable |
| DB | **PostgreSQL (Neon)** | Relationnel pour runs/steps/users ; déjà utilisé |
| Cache/Queue/PubSub | **Redis** (+ worker **arq** ou **Celery**) | File des runs + diffusion live des steps |
| Object storage | **Cloudflare R2 / S3** | Vidéo + captures + artefacts, pas cher, S3-compatible |
| Computer Use (web) | **Playwright** | Le meilleur pour le web : DOM + arbre d'accessibilité, captures, trace, réseau/console, headless |
| Vision (secours) | **Modèle vision (Claude/GPT-4o vision)** | Quand le DOM ne suffit pas (canvas, iframe, app non sémantique) |
| AI abstraction | **LiteLLM** ou wrapper maison | Un seul point pour Claude/GPT/Gemini/Ollama (déjà en local) |
| Isolation runs | **Conteneur éphémère par session** (Docker) | Sandbox, scoping secrets, nettoyage garanti |
| Dev/Deploy | **Docker + docker-compose** ; cloud CPU (Fly.io/Render/VPS) | Les navigateurs tournent sur CPU, pas de GPU |

### Computer Use : pourquoi Playwright et pas PyAutoGUI/Selenium en MVP
- **Playwright** : grounding sémantique (rôle/accessibilité + sélecteurs), attentes auto,
  vidéo/trace native, interception réseau, headless stable -> fiabilité max pour la QA web.
- **Selenium/Puppeteer** : moins ergonomiques, trace/vidéo moins propres.
- **PyAutoGUI + OpenCV/OCR** : pilotage OS par pixels, fragile -> réservé au desktop
  hors-navigateur en **v2** (conteneur Xvfb + VNC + xdotool/PyAutoGUI).
- **Hybride** : DOM/accessibility d'abord (fiable, peu cher) ; **vision en secours**
  (screenshot -> modèle -> coordonnées) uniquement quand le DOM échoue.

---

## 3. Boucle agent (composants §6 du prompt)

1. **Planner Agent** — décompose l'objectif en plan de steps vérifiables (LLM, sortie JSON
   structurée) + **critères de succès**.
2. **Task Decomposition** — plan -> file de steps atomiques (naviguer, cliquer, saisir, lire, assert).
3. **Executor Agent** — exécute chaque step via **tool-calling** (browser.*, files.*, http.*,
   shell restreint), observe (DOM + capture), décide l'action suivante.
4. **Tools / Computer Use** — implémentation concrète (Playwright, FS, etc.).
5. **Validator Agent** — vérifie les critères (assertions), décide *retry / replanifier / échec*.
   C'est l'**oracle** qui rend la QA fiable.
6. **Memory** — court terme (contexte du run) + long terme par projet (sélecteurs connus,
   parcours, apprentissages) pour baisser le coût et hausser la fiabilité.
7. **Final Report** — verdict, steps, preuves (vidéo/captures/logs), bugs -> export
   Markdown/JSON + push UnifyQA/Jira/Azure DevOps.

**Sécurité dans la boucle** : gate **human-approval** avant action risquée (paiement,
suppression, envoi) ; actions destructrices interdites par défaut.

---

## 4. Modèle de données (tables MVP)

- `users`, `organizations`, `memberships` (RBAC)
- `projects` (app cible : URL de base, secrets, config)
- `secrets` (chiffrés, scoping par projet)
- `runs` (prompt, statut, modèle, coût, verdict)
- `run_steps` (index, type d'action, input, observation, capture, statut)
- `artifacts` (vidéo, captures, logs -> pointent vers R2)
- `findings` (bugs : sévérité, preuve, step lié)
- `audit_logs` (qui/quoi/quand — enterprise)

---

## 5. Sécurité entreprise (§7)

Isolation par conteneur éphémère · secrets chiffrés jamais renvoyés en clair · RBAC ·
audit logs · chiffrement repos/transit · **human-approval workflow** · pas de données
sensibles dans URLs/logs · RGPD (rétention configurable, purge, export).

---

## 6. Périmètre MVP 90 jours (§8)

**Obligatoire** : auth + org/projets · créer un run en langage naturel · agent web
(Planner->Executor->Validator) sur parcours simples (login, recherche, checkout) · preuves
(vidéo + captures) · rapport + verdict · dashboard + replay · multi-provider (Claude + Ollama).
**Secondaire** : intégration UnifyQA/Jira · human-approval · CI webhook.
**À éviter** : desktop OS-complet, marketplace, K8s, "toutes apps".

---

## 7. Structure repo proposée (Phase 1 — à valider avant création)

```
autonoma/
  apps/
    web/                 # Next.js (dashboard, création run, replay)
  services/
    api/                 # FastAPI (auth, projets, runs, secrets, ws)
    agent/               # orchestrateur + computer-use engine (Playwright)
      planner/ executor/ validator/ memory/
      tools/             # browser, files, http, shell
      providers/         # abstraction LLM (claude, openai, gemini, ollama)
  packages/
    shared/              # types/schemas partagés
  infra/                 # Dockerfiles, docker-compose, env
  docs/                  # 01-market, 02-architecture, ...
  README.md
```

---

## Décision demandée
Valider la stack (Next.js + FastAPI + Postgres + Redis + Playwright + R2, multi-provider)
et le périmètre MVP. Après validation -> **Phase 1** : scaffolding du repo (structure +
docker-compose + squelettes API/agent/web), livré fichier par fichier.
