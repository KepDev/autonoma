# Déployer Autonoma en production (hôte joignable)

But : rendre le moteur Autonoma joignable en HTTPS depuis le backend UnifyQA
déployé (Render), pour que le connecteur fonctionne hors localhost.

Autonoma = 4 services (api FastAPI, agent worker Chromium+Playwright+Node,
Postgres, Redis) + un LLM **local** Ollama. L'agent est lourd (navigateur) :
vise **un VPS ~2 vCPU / 4 Go RAM minimum** (plus si Ollama tourne sur le même
hôte). Un simple PaaS « web service » ne convient pas bien (Chromium + worker).

## Architecture prod

```
UnifyQA backend (Render) ──HTTPS──> Caddy (TLS auto) ──> api:8000
                                                          ├─ postgres (interne)
                                                          ├─ redis (interne)
                                                          └─ agent (worker) ──> Ollama
```

Le paquet : `infra/docker-compose.prod.yml` + `infra/Caddyfile` +
`infra/.env.prod.example`.

## Pré-requis
- Un VPS Linux avec Docker + Docker Compose (Hetzner, DigitalOcean, Scaleway,
  Oracle… au choix — c'est TON hébergeur/compte).
- Un nom de domaine (ou sous-domaine) dont l'enregistrement DNS A/AAAA pointe
  vers l'IP du VPS **avant** le premier démarrage (Caddy émet le certificat TLS
  à partir de là).
- Les ports 80 et 443 ouverts sur le VPS.

## Décision : où tourne Ollama ?
- **A — Réutiliser ton Ollama local exposé par tunnel** (Cloudflare). Zéro RAM
  LLM sur le VPS. Mets `OLLAMA_BASE_URL=https://<ton-tunnel>` et **n'active pas**
  le profil `ollama`. ⚠️ l'URL trycloudflare change à chaque redémarrage ; pour
  du durable, un tunnel nommé (hostname fixe) est préférable.
- **B — Ollama sur le VPS** (self-contained). Active le profil `ollama` et
  `OLLAMA_BASE_URL=http://ollama:11434`. Prévois +3-4 Go de RAM pour `qwen3:1.7b`.

## Étapes

```bash
# 1) Sur le VPS
git clone https://github.com/KepDev/autonoma.git && cd autonoma
cp infra/.env.prod.example .env
# éditer .env : AUTONOMA_DOMAIN, mots de passe Postgres, DATABASE_URL,
# JWT_SECRET (python -c "import secrets;print(secrets.token_urlsafe(48))"),
# et le choix Ollama (A ou B ci-dessus)

# 2) Démarrer
docker compose -f infra/docker-compose.prod.yml --env-file .env up -d --build
#   (option B) : ajouter --profile ollama, puis :
docker compose -f infra/docker-compose.prod.yml --env-file .env exec ollama ollama pull qwen3:1.7b

# 3) Vérifier
curl -s https://$AUTONOMA_DOMAIN/health         # -> 200
docker compose -f infra/docker-compose.prod.yml --env-file .env logs -f api agent
```

## Créer le compte de service (pour UnifyQA)

```bash
curl -sX POST "https://$AUTONOMA_DOMAIN/auth/register" \
  -H 'Content-Type: application/json' \
  -d '{"email":"unifyqa-connector@autonoma-demo.com","password":"<fort>","name":"UnifyQA Connector","org_name":"UnifyQA Integration"}'
```

## Câbler UnifyQA (backend Render)

Dans les variables d'env du backend UnifyQA :

```
AUTONOMA_URL=https://autonoma.example.com
AUTONOMA_EMAIL=unifyqa-connector@autonoma-demo.com
AUTONOMA_PASSWORD=<le mot de passe du compte de service>
AUTONOMA_TIMEOUT=20
```

Redémarre le backend UnifyQA. `GET /api/v1/autonoma/config` doit renvoyer
`{"configured": true}` et le panneau apparaît sur la page d'un cas de test.
(cf `docs/AUTONOMA_INTEGRATION.md` côté UnifyQA.)

## Exploitation
- **Mises à jour** : `git pull && docker compose -f infra/docker-compose.prod.yml --env-file .env up -d --build`.
- **Sauvegardes** : volumes `pgdata` (base) et `artifacts` (preuves).
- **Sécurité** : Postgres/Redis ne sont PAS exposés (pas de port hôte) ; seul
  Caddy publie 80/443. Garde `JWT_SECRET` et le mot de passe Postgres forts.
- **Ressources** : si l'agent manque de RAM (Chromium), monte la taille du VPS
  ou limite la concurrence des runs.
