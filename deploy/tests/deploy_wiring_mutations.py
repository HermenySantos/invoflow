"""Mutation tests for deploy_wiring.py: each edit of the real deploy.yml must turn it red,
and each harmless reformat must keep it green. An edit that no longer applies fails loudly,
so this file has to be updated whenever deploy.yml drifts.

Run: python deploy/tests/deploy_wiring_mutations.py   (needs PyYAML)
"""

from __future__ import annotations

import re
import sys

from deploy_wiring import DEFAULT_WORKFLOW, check, check_resend_upsert

V = "            bash apply-caddy.sh validate\n"
A = "            bash apply-caddy.sh apply\n"
UP = "            docker compose -f docker-compose.prod.yml --env-file .env up -d --build --remove-orphans\n"
SET_E = "            set -e\n"
COPY_IF = "      - name: Copy stack files\n        if: env.DEPLOY_HOST != ''\n"
ROLL_IF = "      - name: Roll out\n        if: env.DEPLOY_HOST != ''\n"
OVERWRITE = "          overwrite: true\n"
ENVS = "          envs: IMAGE_TAG,GHCR_TOKEN,GHCR_USER\n"
READY_FOR = "            for i in $(seq 1 30); do\n"


def sub(old, new):
    def edit(text):
        if old not in text:
            raise LookupError(f"mutation no longer applies; deploy.yml changed: {old.strip()!r}")
        return text.replace(old, new, 1)
    return edit


def chain(*edits):
    def edit(text):
        for e in edits:
            text = e(text)
        return text
    return edit


def move_copy_after_rollout(text):
    copy = re.search(r"      - name: Copy stack files\n(?:        .*\n|\n)+?(?=      - name: )", text)
    if not copy:
        raise LookupError("copy step not found")
    text = text.replace(copy.group(0), "", 1)
    return text.rstrip("\n") + "\n" + copy.group(0).rstrip("\n") + "\n"


def _widen_env_glob(text):
    old = "/opt/invoflow/.env.resend.??????"
    if old not in text:
        raise LookupError("resend temp glob is not in deploy.yml")
    return text.replace(old, "/opt/invoflow/.env.??????")


def move_overwrite_to_rollout(text):
    text = sub(OVERWRITE, "")(text)
    return sub(ENVS, ENVS + OVERWRITE)(text)


MUST_FAIL = {
    "validate deleted": sub(V, ""),
    "validate || true": sub(V, V.rstrip("\n") + " || true\n"),
    "validate || echo": sub(V, V.rstrip("\n") + " || echo 'validate failed'\n"),
    "validate; true": sub(V, V.rstrip("\n") + "; true\n"),
    "validate commented out": sub(V, "            # bash apply-caddy.sh validate\n"),
    "validate wrapped in if !": sub(V, "            if ! bash apply-caddy.sh validate; then echo warn; fi\n"),
    "validate in a dead branch": sub(V, "            if false; then\n" + V + "            fi\n"),
    "validate after up -d": chain(sub(V, ""), sub(UP, UP + V)),
    "comment decoy, validate after up -d": chain(sub(V, "            # bash apply-caddy.sh validate runs later\n"), sub(UP, UP + V)),
    "validate with deploy/ prefix": sub(V, "            bash deploy/apply-caddy.sh validate\n"),
    "exit 0 before validate": sub(V, "            exit 0\n" + V),
    "set +e after set -e": sub(SET_E, SET_E + "            set +e\n"),
    "set -e after validate": chain(sub(SET_E, ""), sub(V, V + SET_E)),
    "set -e removed": sub(SET_E, ""),
    "apply deleted": sub(A, ""),
    "apply || true": sub(A, A.rstrip("\n") + " || true\n"),
    "apply backgrounded": sub(A, A.rstrip("\n") + " &\n"),
    "apply before up -d": chain(sub(A, ""), sub(UP, A + UP)),
    "apply after the readiness check": chain(sub(A, ""), sub("            exit 1\n", A + "            exit 1\n")),
    "continue-on-error on rollout": sub(ROLL_IF, ROLL_IF + "        continue-on-error: true\n"),
    "continue-on-error on copy": sub(COPY_IF, COPY_IF + "        continue-on-error: true\n"),
    "if: false on copy": sub(COPY_IF, "      - name: Copy stack files\n        if: false\n"),
    "if: false on rollout": sub(ROLL_IF, "      - name: Roll out\n        if: false\n"),
    "if: ${{ false }} on rollout": sub(ROLL_IF, "      - name: Roll out\n        if: ${{ false }}\n"),
    "copy step after rollout": move_copy_after_rollout,
    "overwrite removed": sub(OVERWRITE, ""),
    "overwrite: false": sub(OVERWRITE, "          overwrite: false\n"),
    "overwrite moved to the rollout step": move_overwrite_to_rollout,
    "apply-caddy.sh dropped from source": sub("deploy/Caddyfile,deploy/apply-caddy.sh,", "deploy/Caddyfile,"),
    "RESEND_API_KEY added to envs": sub(ENVS, "          envs: IMAGE_TAG,GHCR_TOKEN,GHCR_USER,RESEND_API_KEY\n"),
    "RESEND_API_KEY secret mapping removed": sub(
        "          RESEND_API_KEY: ${{ secrets.RESEND_API_KEY }}\n", ""
    ),
    "RESEND_API_KEY echoed": sub(
        "            # resend-upsert: start\n",
        "            echo \"$RESEND_API_KEY\"\n            # resend-upsert: start\n",
    ),
    "awk -v exposes RESEND_API_KEY": sub(
        'awk -f - "$awk_input" > "$resend_tmp" <<\'AWK\'\n',
        'awk -v value="$RESEND_API_KEY" -f - "$awk_input" > "$resend_tmp" <<\'AWK\'\n',
    ),
    "|| true after awk": sub("<<'AWK'\n", "<<'AWK' || true\n"),
    "regex drops the equals": sub("RESEND_API_KEY[[:space:]]*=", "RESEND_API_KEY"),
    "drop chmod 600 on the env target": sub('                chmod 600 "$env_target"\n', ""),
    "drop upsert umask 077": sub(
        "              umask 077\n              env_target=.env\n",
        "              env_target=.env\n",
    ),
    "drop upsert trap": sub(
        "              trap 'rm -f \"$resend_tmp\" \"$resend_src\" /opt/invoflow/.resend.tmp /opt/invoflow/.env.resend.??????' EXIT\n",
        "",
    ),
    "drop early resend trap": sub(
        "            trap 'rm -f /opt/invoflow/.resend.tmp /opt/invoflow/.env.resend.??????' EXIT\n",
        "",
    ),
    "trap glob matches every .env. suffix": lambda text: _widen_env_glob(text),
    "key via command substitution in ssh_deploy": sub(
        "ssh_deploy 'umask 077; rm -f /opt/invoflow/.resend.tmp; cat > /opt/invoflow/.resend.tmp; chmod 600 /opt/invoflow/.resend.tmp' < \"$secretfile\"\n",
        "ssh_deploy 'umask 077; rm -f /opt/invoflow/.resend.tmp; echo \"$(cat \"$secretfile\")\" | cat > /opt/invoflow/.resend.tmp; chmod 600 /opt/invoflow/.resend.tmp' < \"$secretfile\"\n",
    ),
    "printenv passed to python argv": sub(
        'python3 - "$keyfile" "$secretfile"',
        'python3 - "$keyfile" "$secretfile" "$(printenv RESEND_API_KEY)"',
    ),
    "indirect expansion in ssh_deploy": sub(
        '"${DEPLOY_USER}@${DEPLOY_HOST}"',
        '"${DEPLOY_USER}@${DEPLOY_HOST}" "${!v}"',
    ),
    "set -o xtrace in the stage step": sub(
        "          set -euo pipefail\n",
        "          set -euo pipefail\n          set -o xtrace\n",
    ),
    "set -o xtrace in the rollout": sub(
        "            set -e\n",
        "            set -e\n            set -o xtrace\n",
    ),
    "runner regex loosened to re_.+": sub(
        're.fullmatch(r"re_[A-Za-z0-9_]+", value)',
        're.fullmatch(r"re_.+", value)',
    ),
    "runner validation removed": sub(
        """          if value == \"\":
              out.write_bytes(b\"\")
              out.chmod(0o600)
              sys.exit(0)
          if re.fullmatch(r\"re_[A-Za-z0-9_]+\", value):
              out.write_bytes(value.encode())
              out.chmod(0o600)
              sys.exit(0)
          sys.stderr.write(\"RESEND_API_KEY malformed\\n\")
          sys.exit(1)
""",
        """          out.write_bytes(value.encode())
          out.chmod(0o600)
          sys.exit(0)
""",
    ),
    "python malformed exit 0": sub("          sys.exit(1)\n", "          sys.exit(0)\n"),
    "stage failure branch does not exit": sub(
        "            ssh_deploy 'rm -f /opt/invoflow/.resend.tmp' || echo \"could not remove staged Resend file\" >&2\n            exit 1\n",
        "            ssh_deploy 'rm -f /opt/invoflow/.resend.tmp' || echo \"could not remove staged Resend file\" >&2\n",
    ),
    "set -e dropped from the stage step": sub("          set -euo pipefail\n", "          set -uo pipefail\n"),
    "|| true on the upload ssh": sub(
        " < \"$secretfile\"\n",
        " < \"$secretfile\" || true\n",
    ),
    "BatchMode removed": sub("              -o BatchMode=yes \\\n", ""),
    "stage if removed": sub(
        "      - name: Stage Resend key\n        if: env.DEPLOY_HOST != ''\n",
        "      - name: Stage Resend key\n",
    ),
    "stage umask removed": sub("          umask 077\n", ""),
    "secret file chmod 644": sub("out.chmod(0o600)", "out.chmod(0o644)"),
    "remote umask removed": sub("umask 077; rm -f /opt/invoflow/.resend.tmp; cat >", "rm -f /opt/invoflow/.resend.tmp; cat >"),
    "remote chmod 600 removed": sub("; chmod 600 /opt/invoflow/.resend.tmp'", "'"),
    "remote rm removed from upload": sub(
        "umask 077; rm -f /opt/invoflow/.resend.tmp; cat > /opt/invoflow/.resend.tmp",
        "umask 077; cat > /opt/invoflow/.resend.tmp",
    ),
    "runner trap removed": sub(
        "          trap 'rm -f \"$keyfile\" \"$secretfile\" \"$known\"' EXIT\n",
        "",
    ),
    "set -x before upsert": sub(
        "            # resend-upsert: start\n",
        "            set -x\n            # resend-upsert: start\n",
    ),
}

MUST_PASS = {
    "unchanged": lambda t: t,
    "rollout step renamed": sub("      - name: Roll out\n", "      - name: Rollout to production\n"),
    "copy step renamed": sub("      - name: Copy stack files\n", "      - name: Ship files\n"),
    "./apply-caddy.sh": chain(sub(V, "            bash ./apply-caddy.sh validate\n"), sub(A, "            ./apply-caddy.sh apply\n")),
    "up flags reordered": sub(UP, "            docker compose -f docker-compose.prod.yml --env-file .env up --remove-orphans -d --build\n"),
    "up without --build": sub(UP, "            docker compose -f docker-compose.prod.yml --env-file .env up -d --remove-orphans\n"),
    "dc alias for up": sub(UP, '            dc() { docker compose -f docker-compose.prod.yml --env-file .env "$@"; }\n            dc up -d --build --remove-orphans\n'),
    'overwrite: "true"': sub(OVERWRITE, '          overwrite: "true"\n'),
    "set -euo pipefail": sub(SET_E, "            set -euo pipefail\n"),
    "set -o errexit": sub(SET_E, "            set -o errexit\n"),
    "trailing comment on validate": sub(V, V.rstrip("\n") + "  # refuse a bad Caddyfile\n"),
    "script: |-": sub("          script: |\n", "          script: |-\n"),
}


def main() -> int:
    base = DEFAULT_WORKFLOW.read_text()
    bad = 0
    for expect_ok, cases in ((False, MUST_FAIL), (True, MUST_PASS)):
        for name, edit in cases.items():
            try:
                edited = edit(base)
                results = check(edited) + check_resend_upsert(edited)
            except LookupError as exc:
                print(f"STALE {name}: {exc}")
                bad += 1
                continue
            ok = all(r[1] for r in results)
            if ok == expect_ok:
                why = "" if ok else "; ".join(n for n, passed, _ in results if not passed)
                print(f"ok    {'green' if ok else 'red  '}  {name}" + (f"  ({why})" if why else ""))
            else:
                print(f"WRONG {'green' if ok else 'red  '}  {name} (expected {'green' if expect_ok else 'red'})")
                bad += 1
    print(f"{len(MUST_FAIL)} must-fail, {len(MUST_PASS)} must-pass, {bad} wrong")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
