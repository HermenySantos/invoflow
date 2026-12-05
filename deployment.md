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

Right after `cd /opt/invoflow`, and before `docker login`, the rollout installs an EXIT trap that removes `/opt/invoflow/.resend.tmp` and a stale upsert temp named `/opt/invoflow/.env.resend.` plus six characters. Other `.env.` files, such as `.env.backup` or `.env.sample`, are left in place. A later trap, installed once `mktemp /opt/invoflow/.env.resend.XXXXXX` has created the temp file, removes that file as well. A login or `sed` failure therefore does not leave the staged key behind.

A symlinked `.env` is not supported. The rollout stops with a clear message before either `sed -i` runs. `sed -i` would otherwise replace the symlink with a regular file.

`sed` keeps a trailing CR. A CRLF file stays CRLF, including when `IMAGE_TAG` or `DOMAIN` is the first line. awk then keeps that line ending for the key line.

The rollout reads `.resend.tmp` and deletes it. awk accepts only `re_` followed by letters, digits, and underscores. The runner strips one trailing newline, one trailing CR, and spaces or tabs around the secret before that check, so a pasted key still matches. A match replaces every assignment of that name, including a leading space or an `export ` prefix, or appends one line, so a later `export RESEND_API_KEY=` line cannot win. `RESEND_API_KEY_OLD` and comments are left as they are. The temp file is created beside `.env`, so `mv` is an atomic rename. The file is left mode 600.

An empty staged file, or no staged file, does not change the key line. Any other value fails the step, and the error line does not include the value. A rejection on the runner happens before the rollout, so `.env` is unchanged. A rejection on the server happens after `IMAGE_TAG` and `DOMAIN` may already have been rewritten; the key line is not.

## Known limits

- **Host key.** The stage step uses `StrictHostKeyChecking=accept-new` with a new empty known_hosts file, so the server's host key is trusted on first use on every run. The rollout's SSH action does not pin a fingerprint either. Pinning would need a host-key secret.
- **GHCR token.** `GHCR_TOKEN` is still passed in the SSH action's `envs` list, so it is in the remote shell command for the deploy. It is the job's `GITHUB_TOKEN` and it expires with the job. `RESEND_API_KEY` is not sent that way.

`api` loads `.env` with `env_file`. Compose resolves that file into the service environment and hashes the result. `docker compose up -d` recreates a container when the hash changes, so a new key replaces the `api` container. The rollout command stays `docker compose up -d --build --remove-orphans`. An unchanged key does not restart `api` by itself (a new `IMAGE_TAG` still does). `backup` also uses `env_file`, so it restarts when the key changes. `web`, `caddy`, and `db` do not carry this variable.

`deploy/tests/deploy_wiring.py` checks that the secret stays out of `envs`, out of `ssh_deploy` arguments, and out of `awk -v`. It runs the stage Python against accepted and rejected values and checks mode 600. It also runs the upsert, the CRLF `sed` lines, a symlinked `.env`, and a failed `docker login`. `deploy/tests/deploy_wiring_mutations.py` runs those checks against broken edits, including `$(cat "$secretfile")`, `printenv` in argv, `set -o xtrace`, a loosened or removed runner check, `|| true` after awk, and a dropped trap, umask, or chmod.
