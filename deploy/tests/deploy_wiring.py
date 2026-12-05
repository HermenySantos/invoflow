"""Check how .github/workflows/deploy.yml wires deploy/apply-caddy.sh into the rollout.

Running this file also runs the RESEND_API_KEY upsert (add, replace, empty no-op,
values containing /, +, and =). deploy_wiring_mutations.py calls check() only.

Run: python deploy/tests/deploy_wiring.py [path/to/deploy.yml]   (needs PyYAML)

Steps are found by what they do, not by name:
  copy step     appleboy/scp-action whose `source` ships deploy/Caddyfile
  rollout step  appleboy/ssh-action whose script runs `compose up -d`
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

DEFAULT_WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/deploy.yml"

KEYWORD_OPENERS = {"if", "for", "while", "until", "case"}
KEYWORD_CLOSERS = {"fi", "done", "esac"}
# Words after which the next word is in command position.
COMMAND_SEPARATORS = {";", "&", "|", "&&", "||", "then", "do", "else", "elif", "{", "(", "!"}
VALIDATE = re.compile(r"^(?:bash\s+|sh\s+)?(?:\./)?apply-caddy\.sh\s+validate$")
APPLY = re.compile(r"^(?:bash\s+|sh\s+)?(?:\./)?apply-caddy\.sh\s+apply$")
UP = re.compile(r"^(?:docker\s+compose|docker-compose|dc)\b.*\sup(?:\s|$)")


def strip_comment(line: str) -> str:
    """Drop a shell comment (a # that starts a word, outside quotes)."""
    quote = None
    prev = " "
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (prev.isspace() or prev in ";&|("):
            return line[:i].rstrip()
        prev = ch
    return line.rstrip()


def heredoc_delimiter(code: str) -> str | None:
    """The delimiter of a heredoc opened on this line, if any (the last one)."""
    delim = None
    for w in words(code):
        if w.startswith("<<-"):
            token = w[3:]
        elif w.startswith("<<"):
            token = w[2:]
        else:
            continue
        if len(token) >= 2 and token[0] == token[-1] and token[0] in "'\"":
            token = token[1:-1]
        if token:
            delim = token
    return delim


def words(line: str) -> list[str]:
    """Split a shell line into words and operators, ignoring quoted text."""
    out, cur, quote = [], "", None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            cur += ch
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            cur += ch
        elif ch.isspace():
            if cur:
                out.append(cur)
            cur = ""
        elif ch in ";&|()":
            if cur:
                out.append(cur)
            cur = ""
            two = line[i : i + 2]
            if two in ("&&", "||", ";;"):
                out.append(two)
                i += 1
            else:
                out.append(ch)
        else:
            cur += ch
        i += 1
    if cur:
        out.append(cur)
    return out


def command_words(ws: list[str]) -> list[str]:
    """The words in command position (first word, and the first after each separator)."""
    cmds, at_start = [], True
    for w in ws:
        if at_start:
            cmds.append(w)
        at_start = w in COMMAND_SEPARATORS
    return cmds


class Script:
    """The Roll out script as top-level statements, with errexit tracked line by line."""

    def __init__(self, text: str):
        self.lines = []  # (index, code, top_level, errexit_before, exits_before)
        depth, errexit, exited = 0, False, False
        heredoc = None
        for idx, raw in enumerate(text.splitlines()):
            if heredoc is not None:
                if raw.strip() == heredoc:
                    heredoc = None
                continue
            code = strip_comment(raw).strip()
            if not code:
                continue
            ws = words(code)
            cmds = command_words(ws)
            # Reserved words count in command position; braces and parens count anywhere
            # outside quotes (`$(...)`, `name() { ...; }`), so one-liners balance out.
            opens = sum(1 for w in cmds if w in KEYWORD_OPENERS) + sum(1 for w in ws if w in ("{", "("))
            closes = sum(1 for w in cmds if w in KEYWORD_CLOSERS) + sum(1 for w in ws if w in ("}", ")"))
            top = depth == 0 and opens == 0 and closes == 0
            self.lines.append((idx, code, top, errexit, exited))
            errexit = self._errexit_after(cmds, ws, errexit)
            if depth == 0 and "exit" in cmds:
                exited = True
            depth = max(0, depth + opens - closes)
            opened = heredoc_delimiter(code)
            if opened:
                heredoc = opened

    @staticmethod
    def _errexit_after(cmds, ws, state):
        if "set" not in cmds:
            return state
        args = ws[ws.index("set") + 1 :]
        for i, a in enumerate(args):
            if a in ("-o", "+o") and i + 1 < len(args) and args[i + 1] == "errexit":
                state = a == "-o"
            elif re.fullmatch(r"-[a-zA-Z]+", a) and "e" in a:
                state = True
            elif re.fullmatch(r"\+[a-zA-Z]+", a) and "e" in a:
                state = False
        return state

    def find(self, pattern: re.Pattern, top_only=True):
        return [ln for ln in self.lines if pattern.search(ln[1]) and (ln[2] or not top_only)]


def falsy_if(value) -> bool:
    if value is False:
        return True
    if isinstance(value, str):
        v = value.strip()
        m = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", v)
        v = (m.group(1) if m else v).strip().lower()
        return v in ("false", "0", "''", '""', "null")
    return False


def truthy(value) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


def check(workflow_text: str) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []

    def add(name, ok, why=""):
        results.append((name, bool(ok), "" if ok else why))
        return ok

    try:
        wf = yaml.safe_load(workflow_text)
    except yaml.YAMLError as exc:
        add("deploy.yml is valid YAML", False, str(exc).splitlines()[0])
        return results

    found = None
    for job_id, job in (wf.get("jobs") or {}).items():
        steps = job.get("steps") or []
        copies = [
            i for i, s in enumerate(steps)
            if str(s.get("uses", "")).startswith("appleboy/scp-action")
            and "deploy/Caddyfile" in [p.strip() for p in str((s.get("with") or {}).get("source", "")).split(",")]
        ]
        rollouts = [
            i for i, s in enumerate(steps)
            if str(s.get("uses", "")).startswith("appleboy/ssh-action")
            and Script(str((s.get("with") or {}).get("script", ""))).find(UP)
        ]
        if copies or rollouts:
            found = (job_id, job, steps, copies, rollouts)
            break
    if not add("a copy step (scp-action shipping deploy/Caddyfile) exists", found and found[3], "none found"):
        return results
    job_id, job, steps, copies, rollouts = found
    if not add("a rollout step (ssh-action running compose up -d) exists in the same job", rollouts, "none found"):
        return results
    add("exactly one copy step and one rollout step", len(copies) == 1 and len(rollouts) == 1,
        f"{len(copies)} copy, {len(rollouts)} rollout")
    copy, rollout = steps[copies[0]], steps[rollouts[0]]
    add("the copy step runs before the rollout step", copies[0] < rollouts[0],
        "rollout would validate the old files")

    source = [p.strip() for p in str((copy.get("with") or {}).get("source", "")).split(",")]
    add("the copy step ships deploy/apply-caddy.sh", "deploy/apply-caddy.sh" in source, f"source: {source}")
    add("the copy step writes in place (overwrite: true)", truthy((copy.get("with") or {}).get("overwrite")),
        f"overwrite: {(copy.get('with') or {}).get('overwrite')!r}")

    for label, obj in (("deploy job", job), ("copy step", copy), ("rollout step", rollout)):
        add(f"{label} has no continue-on-error", not obj.get("continue-on-error"),
            f"continue-on-error: {obj.get('continue-on-error')!r}")
        add(f"{label} is not disabled (if: false)", not falsy_if(obj.get("if")), f"if: {obj.get('if')!r}")

    script = Script(str((rollout.get("with") or {}).get("script", "")))
    validates, applies = script.find(VALIDATE), script.find(APPLY)
    ups = script.find(UP)
    ready = script.find(re.compile(r"health/detailed"), top_only=False)

    add("validate runs as a plain top-level command", validates,
        "missing, commented out, wrapped (if/||/;/&) or inside a block")
    add("apply runs as a plain top-level command", applies,
        "missing, commented out, wrapped (if/||/;/&) or inside a block")
    add("compose up -d runs at top level", ups, "missing")
    if validates and ups:
        add("validate runs before compose up -d", validates[0][0] < ups[0][0], "validate comes after up -d")
    if applies and ups:
        add("apply runs after compose up -d", applies[0][0] > ups[0][0], "apply comes before up -d")
    if applies:
        add("apply runs before the readiness check", ready and applies[0][0] < ready[0][0],
            "readiness check missing or before apply")
    for label, hits in (("validate", validates), ("apply", applies)):
        if hits:
            _, _, _, errexit, exited = hits[0]
            add(f"errexit (set -e) is on when {label} runs", errexit,
                "set -e is missing, comes later, or set +e turned it off")
            add(f"nothing exits the script before {label}", not exited, "an exit before it makes it unreachable")

    raw = str((rollout.get("with") or {}).get("script", ""))
    with_ = rollout.get("with") or {}
    step_env = rollout.get("env") or {}
    envs = [p.strip() for p in str(with_.get("envs", "")).split(",") if p.strip()]
    add("rollout passes RESEND_API_KEY via envs", "RESEND_API_KEY" in envs, f"envs: {envs}")
    add(
        "rollout env maps RESEND_API_KEY from the repository secret",
        str(step_env.get("RESEND_API_KEY", "")).strip() == "${{ secrets.RESEND_API_KEY }}",
        f"env RESEND_API_KEY: {step_env.get('RESEND_API_KEY')!r}",
    )
    add(
        "rollout script does not embed the Resend secret",
        "secrets.RESEND_API_KEY" not in raw,
        "the secret is expanded into the script, which the action prints",
    )
    echoed = re.search(r"\b(?:echo|printf)\b[^\n]*RESEND_API_KEY", raw)
    add("rollout does not echo RESEND_API_KEY", not echoed, echoed.group(0) if echoed else "")
    add(
        "rollout debug is off so envs are not printed",
        not truthy(with_.get("debug")),
        f"debug: {with_.get('debug')!r}",
    )
    upserts = script.find(re.compile(r"<<'AWK'"), top_only=False)
    add(
        "RESEND_API_KEY upsert runs before compose up -d",
        bool(upserts and ups and upserts[0][0] < ups[0][0]),
        "awk upsert missing or after up -d",
    )
    add(
        "compose up does not force-recreate",
        "--force-recreate" not in raw,
        "env_file is in the service hash; up -d already recreates api when it changes",
    )
    sed_resend = re.search(r"\bsed\b[^\n]*RESEND_API_KEY|RESEND_API_KEY[^\n]*\bsed\b", raw)
    add("RESEND_API_KEY is not written with sed", not sed_resend, sed_resend.group(0) if sed_resend else "")
    return results


RESEND_START = "# resend-upsert: start\n"
RESEND_END = "# resend-upsert: end\n"


def rollout_script(workflow_text: str) -> str:
    wf = yaml.safe_load(workflow_text)
    for job in (wf.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if str(step.get("uses", "")).startswith("appleboy/ssh-action"):
                script = str((step.get("with") or {}).get("script", ""))
                if "up -d" in script:
                    return script
    raise LookupError("rollout script not found")


def resend_upsert_block(script: str) -> str:
    start = script.find(RESEND_START)
    end = script.find(RESEND_END)
    if start < 0 or end < 0 or end < start:
        raise LookupError("resend upsert block not found")
    return script[start + len(RESEND_START) : end]


def run_resend_upsert(block: str, content: bytes | None, value: str | None, mode: int = 0o640):
    """Run the rollout's upsert in a temp directory. value None means unset."""
    import os
    import stat
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        env_path = Path(tmp) / ".env"
        before_mtime = None
        if content is not None:
            env_path.write_bytes(content)
            os.chmod(env_path, mode)
            before_mtime = env_path.stat().st_mtime_ns
        env = os.environ.copy()
        env.pop("RESEND_API_KEY", None)
        if value is not None:
            env["RESEND_API_KEY"] = value
        proc = subprocess.run(
            ["bash", "-c", "set -e\n" + block],
            cwd=tmp,
            env=env,
            capture_output=True,
            text=True,
        )
        exists = env_path.exists()
        return {
            "code": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "exists": exists,
            "content": env_path.read_bytes() if exists else None,
            "mode": stat.S_IMODE(env_path.stat().st_mode) if exists else None,
            "mtime": env_path.stat().st_mtime_ns if exists else None,
            "before_mtime": before_mtime,
            "names": sorted(p.name for p in Path(tmp).iterdir()),
        }


def _leak(result: dict, value: str | None) -> str:
    if not value:
        return ""
    leaked = []
    if value in result["stdout"]:
        leaked.append("stdout")
    if value in result["stderr"]:
        leaked.append("stderr")
    return f"value leaked to {', '.join(leaked)}" if leaked else ""


def check_resend_upsert(workflow_text: str) -> list[tuple[str, bool, str]]:
    """Run the rollout upsert: add, replace, empty no-op, and / + = in the value."""
    results: list[tuple[str, bool, str]] = []

    def add(name, ok, why=""):
        results.append((name, bool(ok), "" if ok else why))

    try:
        block = resend_upsert_block(rollout_script(workflow_text))
    except (yaml.YAMLError, LookupError) as exc:
        add("resend upsert block is present", False, str(exc).splitlines()[0])
        return results

    original = b"DOMAIN=invoflow.example.pt\nIMAGE_TAG=abc\n"
    added = run_resend_upsert(block, original, "re_added")
    add(
        "upsert adds RESEND_API_KEY",
        added["code"] == 0
        and added["content"] == original + b"RESEND_API_KEY=re_added\n"
        and added["mode"] == 0o600
        and added["names"] == [".env"]
        and not _leak(added, "re_added"),
        f"code={added['code']} mode={added['mode']} names={added['names']} "
        f"content={added['content']!r} stderr={added['stderr']!r} {_leak(added, 're_added')}",
    )

    replaced_src = b"DOMAIN=invoflow.example.pt\nRESEND_API_KEY=old\nIMAGE_TAG=abc\n"
    replaced = run_resend_upsert(block, replaced_src, "re_new")
    add(
        "upsert replaces RESEND_API_KEY",
        replaced["code"] == 0
        and replaced["content"] == b"DOMAIN=invoflow.example.pt\nRESEND_API_KEY=re_new\nIMAGE_TAG=abc\n"
        and replaced["mode"] == 0o600
        and not _leak(replaced, "re_new"),
        f"code={replaced['code']} content={replaced['content']!r} {_leak(replaced, 're_new')}",
    )

    kept = b"DOMAIN=invoflow.example.pt\nRESEND_API_KEY=keep-me\n"
    empty = run_resend_upsert(block, kept, "", mode=0o640)
    missing = run_resend_upsert(block, None, "")
    unset = run_resend_upsert(block, kept, None, mode=0o640)
    add(
        "empty RESEND_API_KEY leaves .env untouched",
        empty["code"] == 0
        and empty["content"] == kept
        and empty["mode"] == 0o640
        and empty["mtime"] == empty["before_mtime"]
        and missing["code"] == 0
        and not missing["exists"]
        and unset["code"] == 0
        and unset["content"] == kept
        and unset["mode"] == 0o640
        and unset["mtime"] == unset["before_mtime"],
        f"empty content={empty['content']!r} mode={empty['mode']} mtime_changed={empty['mtime'] != empty['before_mtime']}; "
        f"missing exists={missing['exists']} code={missing['code']}; "
        f"unset content={unset['content']!r} mode={unset['mode']}",
    )

    special = "re_/+/=="
    special_src = b"DOMAIN=invoflow.example.pt\n# RESEND_API_KEY=comment\nRESEND_API_KEY=old\nRESEND_API_KEY=stale\n"
    special_run = run_resend_upsert(block, special_src, special)
    expected = b"DOMAIN=invoflow.example.pt\n# RESEND_API_KEY=comment\nRESEND_API_KEY=" + special.encode() + b"\n"
    add(
        "upsert keeps / + = and drops a duplicate key",
        special_run["code"] == 0
        and special_run["content"] == expected
        and special_run["mode"] == 0o600
        and not _leak(special_run, special),
        f"code={special_run['code']} content={special_run['content']!r} {_leak(special_run, special)}",
    )
    return results


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT_WORKFLOW
    text = path.read_text()
    results = check(text) + check_resend_upsert(text)
    for name, ok, why in results:
        print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f"  ({why})" if why else ""))
    failed = sum(1 for _, ok, _ in results if not ok)
    if failed:
        print(f"{failed} check(s) failed", file=sys.stderr)
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
