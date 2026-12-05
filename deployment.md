# Deployment

Production settings live in `/opt/invoflow/.env` on the server (mode 600, owner `deploy`). The Deploy workflow (`.github/workflows/deploy.yml`) copies the stack files there and updates that file over SSH, then runs `docker compose -f docker-compose.prod.yml --env-file .env up -d --build --remove-orphans`. The rest of the server setup is in `deploy/README.md`.

## What the workflow writes

On each deploy the remote script:

- Sets `IMAGE_TAG` to the image that was just pushed.
- Strips stray spaces around `DOMAIN`.
- Upserts `RESEND_API_KEY` only when the repository secret matches `re_` plus letters, digits, and underscores (below).

Other lines in `.env` are left as they were written at first boot (`deploy/.env.example`).

## RESEND_API_KEY

The waitlist confirmation email is sent only when this variable is set in the API process. The signup is still stored when it is empty (`backend/app/services/waitlist_mail.py`).

Add a repository secret named `RESEND_API_KEY` (Settings → Secrets and variables → Actions) when you want those emails. The secret is optional. Until it exists, or while it is empty, the deploy does not change `.env` and does not delete a key that is already there.

The value is not passed through the SSH action's `envs` list. That list is copied into the remote shell command (`export NAME='value'`), so it would sit in the server's process list for the whole deploy. A step before the rollout writes `DEPLOY_SSH_KEY` to a mode-600 file on the runner and opens ssh with `StrictHostKeyChecking=accept-new`. Python reads `RESEND_API_KEY` from the environment and the step sends those bytes on ssh's standard input into `/opt/invoflow/.resend.tmp` (mode 600). The value is not a command argument. The step does not use `set -x`.

The rollout then reads `.resend.tmp` and deletes it. An EXIT trap removes the staged file and the temp file if the script stops early. awk accepts only `re_` followed by letters, digits, and underscores. A match replaces every assignment of that name, including a leading space or an `export ` prefix, or appends one line, so a later `export RESEND_API_KEY=` line cannot win. `RESEND_API_KEY_OLD` and comments are left as they are. The temp file is created in the same directory as the resolved `.env`, so `mv` is an atomic rename. When `.env` is a symlink, the write goes to the target and the symlink stays. A file that uses CRLF keeps CRLF on every line, including the key. The file is left mode 600.

An empty staged file, or no staged file, leaves `.env` untouched. Any other value fails the step. `.env` is not changed, and the error line does not include the value.

`api` loads `.env` with `env_file`. Compose resolves that file into the service environment and hashes the result. `docker compose up -d` recreates a container when the hash changes, so a new key replaces the `api` container. The rollout command stays `docker compose up -d --build --remove-orphans`. An unchanged key does not restart `api` by itself (a new `IMAGE_TAG` still does). `backup` also uses `env_file`, so it restarts when the key changes. `web`, `caddy`, and `db` do not carry this variable.

`deploy/tests/deploy_wiring.py` checks that the secret stays out of `envs`, out of shell expansion, and out of `awk -v`, and it runs the upsert for add, replace, an empty no-op, `export` lines, CRLF, a symlink, a rejected value, and an awk failure. `deploy/tests/deploy_wiring_mutations.py` runs those checks against broken edits, including `|| true` after awk, a dropped trap, umask, or chmod, and `set -x`.
