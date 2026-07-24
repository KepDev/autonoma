# Autonoma — Handoff : framework Playwright généré

À la fin de chaque run, Autonoma **génère un projet Playwright maintenable** qui rejoue les
étapes de l'agent. Objectif : ne pas seulement exécuter une tâche QA une fois, mais laisser
à l'équipe d'automatisation un **code versionnable, extensible et data-driven**.

## Contenu généré (`artifacts/<run_id>/playwright/`)
- `tests/<slug>.spec.ts` — le cas de test (navigate/click/fill/expect dérivés des steps).
- `data/testdata.json` — dataset : `baseURL`, `inputs` (valeurs saisies), `expected`.
- `playwright.config.ts` — config (baseURL, trace, vidéo, reporter HTML).
- `package.json` — scripts (`test`, `report`) + dépendance `@playwright/test`.
- `README.md` — installation & exécution.

## Robustesse du générateur (`agent/codegen.py`)
- `navigate` → `page.goto(data.baseURL, ...)`.
- `click` → `page.click(selector)` ou `page.getByText(...)` (grounding texte).
- `type` → `page.fill(sel, data.inputs.X)` (valeur externalisée dans le dataset).
- `assert` → `toHaveTitle` / `toContainText` (texte attendu), `toBeVisible` (sélecteur/`class=`).
- **Fallback** : si le plan ne fournit pas d'assertion concrète, une assertion est dérivée
  du prompt d'origine, pour que le test généré contienne toujours une vérification réelle.

## API & UI
- `GET /runs/{id}/automation` — aperçu (fichiers + contenus).
- `GET /runs/{id}/automation.zip` — téléchargement du projet complet.
- Dashboard : onglet **automation** (aperçu des specs + bouton « Télécharger .zip »).

## Prise en main côté QA
```bash
unzip autonoma-<run>-playwright.zip -d my-tests && cd my-tests
npm install && npx playwright install chromium
npm test            # rejoue le scénario
npm run report      # rapport HTML (trace, captures, vidéo à l'échec)
```

## Notes
- Modèle par défaut : `qwen3:1.7b` (rapide/CPU). Un modèle plus grand (qwen3:8b, Claude)
  donne de meilleurs plans mais est plus lent — configurable via `OLLAMA_MODEL` / provider.
- Vidéo : un court *settle* après navigation garantit une capture non-blanche.
