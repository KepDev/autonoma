# Autonoma — Étape 1 · Analyse marché & positionnement

> Codename **Autonoma** (renommable). SaaS B2B : un agent IA autonome qui reçoit une
> instruction en langage naturel, planifie, observe un environnement informatique,
> agit (clic / clavier / navigateur / fichiers), vérifie le résultat et produit un
> rapport + preuves.

Ce document est un **livrable de décision**, pas de la théorie : il se termine par une
recommandation ferme de positionnement à valider avant tout code.

---

## 1. Contexte marché (2026)

- Anthropic (**Computer Use** / Claude), OpenAI (**Operator**) et Google proposent des
  agents « généralistes » qui pilotent un ordinateur. Impressionnants en démo mais
  **peu fiables sur des tâches ouvertes**, difficiles à garantir/facturer, et positionnés
  comme *primitives* (API/feature), pas comme produit vertical vendable.
- Le marché **RPA** (UiPath, Automation Anywhere) est mûr mais coûteux, fragile
  (sélecteurs), lent à déployer. La vague « **AI RPA / agentic automation** » arrive mais
  reste horizontale et généraliste.
- **Le gagnant à court terme n'est pas celui qui fait "tout", mais celui qui résout un
  problème borné avec un ROI mesurable et des garanties.**

**Conséquence stratégique :** ne pas affronter Anthropic/OpenAI sur le généraliste.
Prendre un **wedge vertical** fiable, mesurable et crédible, puis élargir vers l'horizontal.

---

## 2. Les trois options (demandées dans le prompt)

| Critère | A · Généraliste | B · Agent entreprise | **C · AI QA Engineer** |
|---|---|---|---|
| Taille du marché | Énorme | Grand | Ciblé mais riche |
| Concurrence directe | Anthropic/OpenAI (perdant) | UiPath + IA RPA | Faible en vertical |
| Fiabilité atteignable | Basse (tâches ouvertes) | Moyenne | **Haute (domaine borné)** |
| ROI démontrable | Flou | Moyen (cycles longs) | **Fort & chiffrable** |
| Preuve de valeur | Difficile | Moyenne | **Évidente (bugs, preuves)** |
| Cycle de vente | Long | Très long (enterprise) | **Court (équipes QA/dev)** |
| Synergie avec l'existant | Aucune | Faible | **Forte → UnifyQA** |
| Time-to-MVP | Long | Long | **Court (web d'abord)** |

### Pourquoi Option C gagne
1. **Domaine borné = fiabilité atteignable.** En QA, le succès est *vérifiable*
   (assertions, statut de parcours, présence d'un élément). Un agent généraliste n'a pas
   d'oracle de succès ; un agent QA en a un par construction.
2. **ROI immédiat et chiffrable.** Un agent qui exécute des parcours, trouve des bugs et
   génère des **preuves (vidéo + captures + logs réseau/console)** remplace/augmente du
   travail manuel facturé.
3. **Synergie décisive avec UnifyQA** (le SaaS QA déjà existant) : Autonoma devient le
   **moteur d'exécution + preuves** branché sur UnifyQA (cas de test, plans, rapports).
   Distribution, crédibilité et premiers utilisateurs **déjà là**.
4. **Différenciation défendable** vs Anthropic/OpenAI : eux vendent une *capacité* (API) ;
   nous vendons un **produit QA** — rapports structurés, intégrations Jira/Azure DevOps,
   CI/CD, gestion des flakies, replay vidéo, human-approval — que les labos ne shippent pas.

### Recommandation
> **Option C — « Autonomous AI QA Engineer », comme wedge.**
> Puis extension vers l'automatisation entreprise généraliste (Option B) une fois le moteur
> Computer Use prouvé. Classique *vertical wedge → horizontal platform*.

---

## 3. Marché ciblé (Option C)

- **Secteurs** : éditeurs SaaS, e-commerce, fintech, agences de dev/QA, ESN, scale-ups produit.
- **Acheteurs / personas** : Head of QA / QA Lead, VP Engineering, Head of Product,
  fondateurs de startups sans QA dédiée, agences qui vendent de la QA.
- **Problèmes résolus** :
  - QA manuelle lente, répétitive, coûteuse, non traçable.
  - Automatisation Playwright/Selenium coûteuse à écrire **et à maintenir** (sélecteurs).
  - Manque de **preuves** exploitables pour les tickets de bug.
  - Régressions/parcours critiques négligés faute de temps.
- **Cas d'usage les plus rentables** :
  1. **Régression de parcours critiques** (login, checkout/paiement, onboarding) en langage
     naturel, avec preuves — récurrent, forte valeur.
  2. **Testing exploratoire assisté** : « trouve les bugs de cette app » → rapport priorisé.
  3. **Reproduction de bug + preuve** à partir d'une description ticket.
  4. **Vérification pré-release** branchée sur la CI/CD (gate qualité).

---

## 4. Différenciation (le « pourquoi nous »)

| Eux (Operator/Computer Use) | Nous (Autonoma, vertical QA) |
|---|---|
| Capacité générique, API | Produit QA complet, orienté outcome |
| Pas d'oracle de succès | Assertions + validation par construction |
| Pas de preuves structurées | Vidéo + captures + logs réseau/console + rapport |
| Pas d'intégrations métier | UnifyQA, Jira, Azure DevOps, CI/CD, Slack/Teams |
| Fiabilité pixel/vision instable | **Grounding DOM/accessibility** d'abord, vision en secours |
| Un seul modèle | **Multi-modèle** (Claude/GPT/Gemini + Ollama local coût/souveraineté) |

---

## 5. Business model (esquisse)

- **SaaS abonnement** + **crédits d'exécution** (1 run = N steps LLM + temps navigateur).
- Paliers : *Solo/Startup* (self-serve) → *Team* → *Enterprise* (SSO, isolation dédiée,
  on-prem/VPC, RGPD, audit). **API access** en add-on.
- Marge : router les tâches simples vers **Ollama local / petits modèles**, réserver
  Claude/GPT aux étapes de planning/raisonnement.

---

## 6. Ce qu'on ne fait PAS au début (discipline)

- Pas d'agent desktop OS-complet en v1 (navigateur d'abord → ~80 % des besoins QA).
- Pas de marketplace d'agents en v1.
- Pas de multi-cloud ni Kubernetes en MVP (sur-ingénierie).
- Pas de « toutes les apps du monde » — on garantit le **web** d'abord.

---

## Décision demandée
Valider **Option C (AI QA Engineer, wedge)** + le nom **Autonoma** (ou en proposer un autre)
avant l'architecture détaillée puis le scaffolding (Phase 1).
