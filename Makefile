.PHONY: up down logs api-shell fmt

up:            ## build + start the full stack (postgres, redis, api, agent)
	cd infra && docker compose --env-file ../.env up --build

down:
	cd infra && docker compose down

logs:
	cd infra && docker compose logs -f api agent

seed-run:      ## fire a sample run at the API
	curl -s -X POST http://localhost:8000/runs \
	  -H 'Content-Type: application/json' \
	  -d '{"prompt":"Va sur https://example.com et vérifie que le titre contient Example"}' | jq .
