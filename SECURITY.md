# Security Policy

## Reporting a vulnerability
Please **do not** open a public issue. Use GitHub's private
[Security Advisories](https://github.com/KepDev/autonoma/security/advisories/new) for this repository.
Include steps to reproduce and the affected version/commit. You'll get an acknowledgement within a few days.

## Hardening you should know about
- `APP_ENV=production` refuses to boot with a weak `JWT_SECRET` (<32 chars) or `CORS_ORIGINS=*`.
- Set `ALLOW_REGISTRATION=false` once your accounts exist.
- The agent drives a real browser from user prompts. Navigation is limited to http/https; cloud-metadata
  and link-local addresses are always blocked. For shared/hosted setups also set
  `ALLOW_PRIVATE_NETWORK=false` and an `ALLOWED_DOMAINS` allow-list.
- Risky actions (payments, deletes, ...) are blocked until a run is explicitly approved.
- Run behind a TLS reverse proxy (the production compose ships Caddy) and set `TRUST_PROXY_HEADERS=true`.
- Never commit `.env`; store test credentials as secrets, not in prompts (prompts and evidence are stored).
