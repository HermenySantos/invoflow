# Deployment

Production settings live in `/opt/invoflow/.env` on the server (mode 600, owner `deploy`). The Deploy workflow (`.github/workflows/deploy.yml`) copies the stack files there and updates that file over SSH, then runs `docker compose -f docker-compose.prod.yml --env-file .env up -d --build --remove-orphans`. The rest of the server setup is in `deploy/README.md`.

## What the workflow writes

On each deploy the remote script:

- Sets `IMAGE_TAG` to the image that was just pushed.
- Strips stray spaces around `DOMAIN`.
- Upserts `RESEND_API_KEY` only when the repository secret is non-empty (below).

Other lines in `.env` are left as they were written at first boot (`deploy/.env.example`).

## RESEND_API_KEY

The waitlist confirmation email is sent only when this variable is set in the API process. The signup is still stored when it is empty (`backend/app/services/waitlist_mail.py`).

Add a repository secret named `RESEND_API_KEY` (Settings → Secrets and variables → Actions) when you want those emails. The secret is optional. Until it exists, or while it is empty, the deploy does not change `.env` and does not delete a key that is already there.

The rollout step maps the secret onto an environment variable and passes the name `RESEND_API_KEY` in the SSH action's `envs` list, next to `IMAGE_TAG`, `GHCR_TOKEN`, and `GHCR_USER`. The value is not placed in the script body. The step does not echo it, and `debug` is left off: that action prints the exported variables only when debug is on.

On the server, before `docker compose up`, a non-empty value is written with awk. The program reads `RESEND_API_KEY` from the environment and writes `RESEND_API_KEY=<value>` into the file. It replaces the existing assignment line or appends one, and it drops a duplicate assignment so an older line cannot win. `/`, `+`, and `=` are copied literally. The file is left mode 600. A temporary file used for the write is removed when the script exits.

`api` loads `.env` with `env_file`. Compose resolves that file into the service environment and hashes the result. `docker compose up -d` recreates a container when the hash changes, so a new key replaces the `api` container. The rollout command stays `docker compose up -d --build --remove-orphans`. An unchanged key does not restart `api` by itself (a new `IMAGE_TAG` still does). `backup` also uses `env_file`, so it restarts when the key changes. `web`, `caddy`, and `db` do not carry this variable.

`deploy/tests/deploy_wiring.py` checks that the secret is passed through `envs`, not echoed, and not written with `sed`, and it runs the upsert for add, replace, an empty no-op, and a value containing `/`, `+`, and `=`.
