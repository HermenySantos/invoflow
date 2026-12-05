"""Check how .github/workflows/deploy.yml wires deploy/apply-caddy.sh into the rollout.

Running this file also runs the RESEND_API_KEY upsert (add, replace, empty no-op,
export lines, CRLF, symlink, rejected values, and a failed awk).
deploy_wiring_mutations.py calls check() and check_resend_upsert().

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
    stages = [
        i for i, s in enumerate(steps)
        if "cat > /opt/invoflow/.resend.tmp" in str(s.get("run") or "")
    ]
    add("a stage step streams RESEND_API_KEY over ssh stdin", len(stages) == 1, f"{len(stages)} stage steps")
    if stages:
        stage = steps[stages[0]]
        stage_run = str(stage.get("run") or "")
        stage_env = stage.get("env") or {}
        add("the stage step runs after copy and before rollout", copies[0] < stages[0] < rollouts[0],
            f"copy {copies[0]} stage {stages[0]} rollout {rollouts[0]}")
        add("stage step has no continue-on-error", not stage.get("continue-on-error"),
            f"continue-on-error: {stage.get('continue-on-error')!r}")
        add("stage step is not disabled (if: false)", not falsy_if(stage.get("if")), f"if: {stage.get('if')!r}")
        add(
            "stage env maps RESEND_API_KEY from the repository secret",
            str(stage_env.get("RESEND_API_KEY", "")).strip() == "${{ secrets.RESEND_API_KEY }}",
            f"env RESEND_API_KEY: {stage_env.get('RESEND_API_KEY')!r}",
        )
        add("stage accepts a new host key", "StrictHostKeyChecking=accept-new" in stage_run, "missing accept-new")
        add("stage keeps the ssh key mode 600", "key.chmod(0o600)" in stage_run, "key file is not chmod 600")
        add("stage secret file is mode 600", stage_run.count("out.chmod(0o600)") == 2 and "0o644" not in stage_run,
            "secret file chmod")
        add("stage does not expand RESEND_API_KEY in the shell", not _resend_shell_expansion(stage_run), "shell expansion")
        add("stage does not enable set -x or xtrace", "set -x" not in stage_run and "xtrace" not in stage_run, "trace")
        add("stage uses set -euo pipefail", "set -euo pipefail" in stage_run, "set -e")
        add("stage sets umask 077 on its own line", any(line.strip() == "umask 077" for line in stage_run.splitlines()), "umask")
        add("stage trap removes the runner temp files",
            'trap \'rm -f "$keyfile" "$secretfile" "$known"\' EXIT' in stage_run, "trap")
        add("stage ssh uses BatchMode", "BatchMode=yes" in stage_run, "BatchMode")
        add("stage if requires DEPLOY_HOST", "DEPLOY_HOST" in str(stage.get("if") or ""), f"if: {stage.get('if')!r}")
        add("stage failure branch exits 1", bool(re.search(r"(?m)^\s*exit 1\s*$", stage_run)), "exit 1")
        add("stage validates with the re_ pattern", 're.fullmatch(r"re_[A-Za-z0-9_]+", value)' in stage_run, "regex")
        add("stage rejects a bad value with sys.exit(1)", "sys.exit(1)" in stage_run, "sys.exit")
        problems = _stage_ssh_problems(stage_run)
        add("stage ssh_deploy args do not carry the key", not problems, "; ".join(problems))
        upload = _ssh_deploy_upload(stage_run)
        add("stage upload sets umask, removes, and chmods the remote file",
            upload is not None and "umask 077" in upload and "rm -f /opt/invoflow/.resend.tmp" in upload
            and "chmod 600 /opt/invoflow/.resend.tmp" in upload and "||" not in _ssh_deploy_upload_line(stage_run),
            f"upload: {upload!r}")
    add("rollout envs does not include RESEND_API_KEY", "RESEND_API_KEY" not in envs, f"envs: {envs}")
    add("rollout env does not carry RESEND_API_KEY", "RESEND_API_KEY" not in step_env, "ssh-action env")
    add("rollout script does not expand RESEND_API_KEY", not _resend_shell_expansion(raw), "shell expansion")
    add("rollout script does not embed the Resend secret", "secrets.RESEND_API_KEY" not in raw, "secret in script")
    add("rollout does not pass the key to awk -v", "awk -v" not in raw, "awk -v")
    add("rollout does not enable set -x or xtrace", "set -x" not in raw and "xtrace" not in raw, "trace")
    add("awk failure is not ignored", "<<'AWK' ||" not in raw and "\nAWK ||" not in raw, "|| after awk")
    add("upsert uses umask 077", "umask 077" in raw, "umask")
    add("upsert trap removes the temp files",
        'trap \'rm -f "$resend_tmp" "$resend_src" /opt/invoflow/.resend.tmp /opt/invoflow/.env.resend.??????\' EXIT' in raw,
        "trap")
    add("upsert chmod 600 on the env target", 'chmod 600 "$env_target"' in raw, "chmod")
    add("upsert mktemp is beside .env", "mktemp /opt/invoflow/.env.resend.XXXXXX" in raw, "mktemp")
    add(
        "trap glob does not match every .env. suffix",
        ".env.??????" not in raw.replace(".env.resend.??????", ""),
        "broad .env.?????? glob",
    )
    early = "trap 'rm -f /opt/invoflow/.resend.tmp /opt/invoflow/.env.resend.??????' EXIT"
    cd_at, trap_at = raw.find("cd /opt/invoflow\n"), raw.find(early)
    login_at, sed_at, link_at = raw.find("docker login ghcr.io"), raw.find("sed -i"), raw.find("[ -L .env ]")
    add("staged key trap is installed before docker login",
        0 <= cd_at < trap_at < login_at, "trap is missing or after docker login")
    add("a symlinked .env is rejected before sed",
        0 <= link_at < sed_at and "a symlinked .env is not supported" in raw, "symlink check")
    add(
        "upsert matches export and spaced RESEND_API_KEY assignments",
        "export[[:space:]]+" in raw and "RESEND_API_KEY[[:space:]]*=" in raw,
        "regex",
    )
    add("upsert accepts only re_ keys", "re_[A-Za-z0-9_]+" in raw, "pattern")
    add("upsert refuses an empty awk result", '[ ! -s "$resend_tmp" ]' in raw, "empty guard")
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


def _resend_shell_expansion(text: str) -> bool:
    return bool(re.search(r"\$\{?RESEND_API_KEY\b", text))


def _strip_python_heredoc(stage_run: str) -> str:
    return re.sub(r"<<'PY'\n.*?\nPY\n", "", stage_run, count=1, flags=re.S)


def _ssh_deploy_body(stage_run: str) -> str:
    match = re.search(r"ssh_deploy\(\) \{\n(.*?)\n\}", stage_run, re.S)
    return match.group(1) if match else ""


def _ssh_deploy_arguments(stage_run: str) -> list[str]:
    body = _strip_python_heredoc(stage_run)
    return re.findall(r"(?m)^[ \t]*ssh_deploy '((?:\\'|[^'])*)'", body)


def _ssh_deploy_upload(stage_run: str) -> str | None:
    for arg in _ssh_deploy_arguments(stage_run):
        if "cat > /opt/invoflow/.resend.tmp" in arg:
            return arg
    return None


def _ssh_deploy_upload_line(stage_run: str) -> str:
    for line in _strip_python_heredoc(stage_run).splitlines():
        if "ssh_deploy '" in line and "cat > /opt/invoflow/.resend.tmp" in line:
            return line
    return ""


def _stage_ssh_problems(stage_run: str) -> list[str]:
    """Arguments and the ssh_deploy body must not put the key on a command line."""
    problems = []
    body = _ssh_deploy_body(stage_run)
    if not body:
        return ["ssh_deploy function missing"]
    allowed = {"${DEPLOY_USER}", "${DEPLOY_HOST}"}
    chunks = [body, *_ssh_deploy_arguments(stage_run)]
    for chunk in chunks:
        if "$(" in chunk or "`" in chunk:
            problems.append("command substitution")
        if "${!" in chunk:
            problems.append("indirect expansion")
        for expansion in re.findall(r"\$\{[^}]+\}", chunk):
            if expansion not in allowed:
                problems.append(f"expansion {expansion}")
    for arg in _ssh_deploy_arguments(stage_run):
        if "secretfile" in arg:
            problems.append("secretfile inside ssh_deploy argument")
    shell = _strip_python_heredoc(stage_run)
    if '< "$secretfile"' not in shell:
        problems.append("secretfile is not the stdin redirect")
    for subcmd in re.findall(r"\$\([^)]*\)", shell):
        if subcmd != "$(mktemp)":
            problems.append(f"command substitution {subcmd}")
    if "`" in shell:
        problems.append("backtick")
    return problems


def stage_python(stage_run: str) -> str:
    match = re.search(r"<<'PY'\n(.*)\nPY\n", stage_run, re.S)
    if not match:
        raise LookupError("stage python block not found")
    return match.group(1) + "\n"


def run_stage_python(source: str, value: str, ssh_key: str = "fake-ssh-key"):
    import os
    import stat
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        key_path = Path(tmp) / "key"
        secret_path = Path(tmp) / "secret"
        env = os.environ.copy()
        env["RESEND_API_KEY"] = value
        env["DEPLOY_SSH_KEY"] = ssh_key
        proc = subprocess.run(
            ["python3", "-", str(key_path), str(secret_path)],
            input=source,
            text=True,
            capture_output=True,
            env=env,
        )
        def mode(path: Path):
            return stat.S_IMODE(path.stat().st_mode) if path.exists() else None
        return {
            "code": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "secret": secret_path.read_bytes() if secret_path.exists() else None,
            "secret_mode": mode(secret_path),
            "key_mode": mode(key_path),
            "key": key_path.read_bytes() if key_path.exists() else None,
        }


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


def run_resend_upsert(
    block: str,
    content: bytes | None,
    value: str | None,
    mode: int = 0o640,
    prefix: str = "",
    setup=None,
):
    """Run the rollout upsert. value None means no staged file. The value is not exported."""
    import os
    import stat
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        if setup:
            setup(root)
        env_path = root / ".env"
        if content is not None and not env_path.exists() and setup is None:
            env_path.write_bytes(content)
            os.chmod(env_path, mode)
        before = env_path.read_bytes() if env_path.exists() else None
        before_mode = stat.S_IMODE(env_path.lstat().st_mode) if env_path.exists() or env_path.is_symlink() else None
        before_mtime = env_path.lstat().st_mtime_ns if env_path.exists() or env_path.is_symlink() else None
        was_link = env_path.is_symlink()
        link_target = os.readlink(env_path) if was_link else None
        if value is not None:
            staged = root / ".resend.tmp"
            staged.write_bytes(value.encode())
            os.chmod(staged, 0o600)
        env = os.environ.copy()
        env.pop("RESEND_API_KEY", None)
        rooted = block.replace("/opt/invoflow", tmp)
        proc = subprocess.run(
            ["bash", "-c", "set -e\n" + prefix + rooted],
            cwd=tmp,
            env=env,
            capture_output=True,
            text=True,
        )
        exists = env_path.exists() or env_path.is_symlink()
        return {
            "code": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "exists": exists,
            "content": env_path.read_bytes() if exists and not env_path.is_symlink() else (
                env_path.read_bytes() if exists else None
            ),
            "mode": stat.S_IMODE(env_path.stat().st_mode) if exists and not env_path.is_symlink() else (
                stat.S_IMODE(env_path.stat().st_mode) if exists else None
            ),
            "mtime": env_path.lstat().st_mtime_ns if env_path.is_symlink() or env_path.exists() else None,
            "before": before,
            "before_mode": before_mode,
            "before_mtime": before_mtime,
            "symlink": env_path.is_symlink(),
            "link_target": os.readlink(env_path) if env_path.is_symlink() else link_target,
            "names": sorted(p.name for p in root.iterdir()),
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


def _quiet(result: dict, value: str | None) -> bool:
    if _leak(result, value):
        return False
    if value and "\n" in value and value.split("\n", 1)[1] in (result["stdout"] + result["stderr"]):
        return False
    return ".resend.tmp" not in result["names"] and not any(name.startswith(".env.") for name in result["names"])


def _stage_run(workflow_text: str) -> str:
    wf = yaml.safe_load(workflow_text)
    for job in (wf.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            run = str(step.get("run") or "")
            if "cat > /opt/invoflow/.resend.tmp" in run:
                return run
    raise LookupError("stage step not found")


def _run_rollout(script: str, symlink: bool = False, login_fails: bool = False, succeed: bool = False):
    import os
    import stat
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        real = root / "real.env"
        original = b"IMAGE_TAG=old\r\nDOMAIN=ex.test\r\n" if symlink else b"IMAGE_TAG=old\nDOMAIN=ex.test\n"
        if symlink:
            real.write_bytes(original)
            (root / ".env").symlink_to("real.env")
        else:
            (root / ".env").write_bytes(original)
        (root / ".resend.tmp").write_text("re_New_1")
        os.chmod(root / ".resend.tmp", 0o600)
        keepers = {}
        for name in (".env.backup", ".env.sample"):
            path = root / name
            path.write_text(f"keep {name}\n")
            keepers[name] = path.read_text()
        stale = root / ".env.resend.ABCDEF"
        stale.write_text("stale resend temp")
        os.chmod(stale, 0o600)
        if succeed:
            script_path = root / "apply-caddy.sh"
            script_path.write_text("#!/bin/sh\nexit 0\n")
            script_path.chmod(0o755)
        bindir = root / "bin"
        bindir.mkdir()
        docker = bindir / "docker"
        login = "exit 1" if login_fails else "exit 0"
        docker.write_text(f"#!/bin/sh\nif [ \"$1\" = login ]; then {login}; fi\nexit 0\n")
        docker.chmod(0o755)
        env = os.environ.copy()
        env["PATH"] = f"{bindir}:{env.get('PATH', '')}"
        env["GHCR_TOKEN"] = "token"
        env["GHCR_USER"] = "user"
        env["IMAGE_TAG"] = "abc123"
        rooted = script.replace("/opt/invoflow", str(root))
        proc = subprocess.run(["bash", "-c", rooted], cwd=root, env=env, capture_output=True, text=True)
        env_path = root / ".env"
        return {
            "code": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "symlink": env_path.is_symlink(),
            "link_target": os.readlink(env_path) if env_path.is_symlink() else None,
            "real": real.read_bytes() if real.exists() else None,
            "env": env_path.read_bytes() if env_path.exists() and not env_path.is_symlink() else None,
            "staged": (root / ".resend.tmp").exists(),
            "stale": stale.exists(),
            "keepers": {name: (root / name).read_text() if (root / name).exists() else None for name in keepers},
        }


def _run_seds_and_upsert(script: str, block: str, initial: bytes):
    import os
    import subprocess
    import tempfile

    seds = [line.strip() for line in script.splitlines() if line.strip().startswith("sed -i")]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ".env").write_bytes(initial)
        (root / ".resend.tmp").write_bytes(b"re_New_1")
        os.chmod(root / ".resend.tmp", 0o600)
        body = "set -e\n" + "\n".join(seds) + "\n" + block.replace("/opt/invoflow", str(root))
        env = os.environ.copy()
        env["IMAGE_TAG"] = "abc123"
        proc = subprocess.run(["bash", "-c", body], cwd=root, env=env, capture_output=True, text=True)
        return {
            "code": proc.returncode,
            "stderr": proc.stderr,
            "content": (root / ".env").read_bytes(),
        }


def check_resend_upsert(workflow_text: str) -> list[tuple[str, bool, str]]:
    """Run the rollout upsert: add, replace, empty no-op, validation, CRLF, symlink, awk failure."""
    results: list[tuple[str, bool, str]] = []

    def add(name, ok, why=""):
        results.append((name, bool(ok), "" if ok else why))

    try:
        block = resend_upsert_block(rollout_script(workflow_text))
    except (yaml.YAMLError, LookupError) as exc:
        add("resend upsert block is present", False, str(exc).splitlines()[0])
        return results

    original = b"DOMAIN=invoflow.example.pt\nIMAGE_TAG=abc\nRESEND_API_KEY_OLD=re_keep_old\n# RESEND_API_KEY=re_commented\n"
    added = run_resend_upsert(block, original, "re_Ab9_x")
    add(
        "upsert adds RESEND_API_KEY and keeps look-alikes",
        added["code"] == 0
        and added["content"] == original + b"RESEND_API_KEY=re_Ab9_x\n"
        and added["mode"] == 0o600
        and _quiet(added, "re_Ab9_x"),
        f"code={added['code']} mode={added['mode']} names={added['names']} content={added['content']!r} {_leak(added, 're_Ab9_x')}",
    )

    replaced_src = b"DOMAIN=invoflow.example.pt\nRESEND_API_KEY=re_old\nIMAGE_TAG=abc\n"
    replaced = run_resend_upsert(block, replaced_src, "re_New_1")
    add(
        "upsert replaces RESEND_API_KEY",
        replaced["code"] == 0
        and replaced["content"] == b"DOMAIN=invoflow.example.pt\nRESEND_API_KEY=re_New_1\nIMAGE_TAG=abc\n"
        and replaced["mode"] == 0o600
        and _quiet(replaced, "re_New_1"),
        f"code={replaced['code']} content={replaced['content']!r} {_leak(replaced, 're_New_1')}",
    )

    exported = b"APP=1\nRESEND_API_KEY=re_first\nexport RESEND_API_KEY=re_exported\n  RESEND_API_KEY=re_spaced\n"
    export_run = run_resend_upsert(block, exported, "re_Kept_9")
    add(
        "upsert collapses export and spaced RESEND_API_KEY lines",
        export_run["code"] == 0
        and export_run["content"] == b"APP=1\nRESEND_API_KEY=re_Kept_9\n"
        and b"re_exported" not in export_run["content"]
        and _quiet(export_run, "re_Kept_9"),
        f"content={export_run['content']!r}",
    )

    kept = b"DOMAIN=invoflow.example.pt\nRESEND_API_KEY=re_keep\n"
    empty = run_resend_upsert(block, kept, "", mode=0o640)
    unset = run_resend_upsert(block, kept, None, mode=0o640)
    add(
        "empty or unset RESEND_API_KEY leaves .env untouched",
        empty["code"] == 0
        and empty["content"] == kept
        and empty["mode"] == 0o640
        and empty["mtime"] == empty["before_mtime"]
        and unset["code"] == 0
        and unset["content"] == kept
        and unset["mode"] == 0o640
        and unset["mtime"] == unset["before_mtime"]
        and _quiet(empty, None)
        and _quiet(unset, None),
        f"empty mode={empty['mode']} mtime_changed={empty['mtime'] != empty['before_mtime']} content={empty['content']!r}; "
        f"unset mode={unset['mode']} content={unset['content']!r}",
    )

    same = run_resend_upsert(block, kept, "re_keep", mode=0o644)
    add(
        "unchanged key still ends mode 600",
        same["code"] == 0 and same["content"] == kept and same["mode"] == 0o600 and _quiet(same, "re_keep"),
        f"mode={same['mode']} content={same['content']!r}",
    )

    crlf_src = b"A=1\r\nRESEND_API_KEY=re_old\r\nB=2\r\n"
    crlf = run_resend_upsert(block, crlf_src, "re_New_1")
    add(
        "upsert keeps CRLF line endings",
        crlf["code"] == 0 and crlf["content"] == b"A=1\r\nRESEND_API_KEY=re_New_1\r\nB=2\r\n" and _quiet(crlf, "re_New_1"),
        f"content={crlf['content']!r}",
    )

    try:
        full = rollout_script(workflow_text)
        stage_run = _stage_run(workflow_text)
        py = stage_python(stage_run)
    except (yaml.YAMLError, LookupError) as exc:
        add("stage python and rollout script are present", False, str(exc).splitlines()[0])
        return results

    linked = _run_rollout(full, symlink=True)
    add(
        "a symlinked .env fails before sed",
        linked["code"] != 0
        and linked["symlink"]
        and linked["link_target"] == "real.env"
        and linked["real"] == b"IMAGE_TAG=old\r\nDOMAIN=ex.test\r\n"
        and not linked["staged"]
        and "not supported" in linked["stderr"],
        f"code={linked['code']} symlink={linked['symlink']} real={linked['real']!r} stderr={linked['stderr']!r}",
    )

    login = _run_rollout(full, login_fails=True)
    add(
        "a failed docker login removes only the resend temp files",
        login["code"] != 0
        and not login["staged"]
        and not login["stale"]
        and login["keepers"] == {".env.backup": "keep .env.backup\n", ".env.sample": "keep .env.sample\n"}
        and login["env"] == b"IMAGE_TAG=old\nDOMAIN=ex.test\n",
        f"code={login['code']} staged={login['staged']} stale={login['stale']} keepers={login['keepers']!r} env={login['env']!r} stderr={login['stderr']!r}",
    )

    done = _run_rollout(full, succeed=True)
    add(
        "a successful deploy keeps .env.backup and .env.sample",
        done["code"] == 0
        and not done["staged"]
        and not done["stale"]
        and done["keepers"] == {".env.backup": "keep .env.backup\n", ".env.sample": "keep .env.sample\n"}
        and b"RESEND_API_KEY=re_New_1\n" in done["env"]
        and b"IMAGE_TAG=abc123\n" in done["env"],
        f"code={done['code']} staged={done['staged']} stale={done['stale']} keepers={done['keepers']!r} env={done['env']!r} stderr={done['stderr']!r}",
    )

    crlf_flow = _run_seds_and_upsert(full, block, b"IMAGE_TAG=old\r\nDOMAIN=  ex.test  \r\n")
    add(
        "IMAGE_TAG and DOMAIN seds keep CRLF on line 1",
        crlf_flow["code"] == 0 and crlf_flow["content"] == (
            b"IMAGE_TAG=abc123\r\nDOMAIN=ex.test\r\nRESEND_API_KEY=re_New_1\r\n"
        ),
        f"code={crlf_flow['code']} content={crlf_flow['content']!r} stderr={crlf_flow['stderr']!r}",
    )
    domain_first = _run_seds_and_upsert(full, block, b"DOMAIN=  ex.test  \r\nIMAGE_TAG=old\r\n")
    add(
        "DOMAIN on line 1 of a CRLF file stays CRLF",
        domain_first["code"] == 0 and domain_first["content"] == (
            b"DOMAIN=ex.test\r\nIMAGE_TAG=abc123\r\nRESEND_API_KEY=re_New_1\r\n"
        ),
        f"code={domain_first['code']} content={domain_first['content']!r} stderr={domain_first['stderr']!r}",
    )

    for label, value, expect in (
        ("plain", "re_Ab9_x", b"re_Ab9_x"),
        ("trailing newline", "re_Ab9_x\n", b"re_Ab9_x"),
        ("trailing crlf", "re_Ab9_x\r\n", b"re_Ab9_x"),
        ("surrounding spaces", " \tre_Ab9_x \n", b"re_Ab9_x"),
    ):
        got = run_stage_python(py, value)
        add(
            f"stage python accepts {label}",
            got["code"] == 0
            and got["secret"] == expect
            and got["secret_mode"] == 0o600
            and got["key_mode"] == 0o600
            and value not in got["stdout"] and (value.strip(" \t\r\n") not in got["stderr"] or value.strip(" \t\r\n") == ""),
            f"code={got['code']} secret={got['secret']!r} modes={got['secret_mode']}/{got['key_mode']} stderr={got['stderr']!r}",
        )
    empty_py = run_stage_python(py, "")
    add(
        "stage python writes an empty file for an empty secret",
        empty_py["code"] == 0 and empty_py["secret"] == b"" and empty_py["secret_mode"] == 0o600,
        f"code={empty_py['code']} secret={empty_py['secret']!r} mode={empty_py['secret_mode']}",
    )
    for label, value in (
        ("slash", "re_/bad"),
        ("newline injection", "re_x\nDATABASE_URL=postgres://evil"),
        ("dollar", "re_$HOME_x"),
        ("bare prefix", "re_"),
        ("wrong case", "RE_abc"),
        ("internal space", "re_ abc"),
        ("extra newline", "re_Ab9_x\n\n"),
    ):
        got = run_stage_python(py, value)
        leaked = value in got["stdout"] or value in got["stderr"]
        add(
            f"stage python rejects {label}",
            got["code"] != 0 and "malformed" in got["stderr"] and not leaked
            and got["secret"] in (None, b""),
            f"code={got['code']} secret={got['secret']!r} stderr={got['stderr']!r}",
        )

    created = run_resend_upsert(block, None, "re_New_1")
    add(
        "upsert creates a missing .env",
        created["code"] == 0
        and created["content"] == b"RESEND_API_KEY=re_New_1\n"
        and created["mode"] == 0o600
        and _quiet(created, "re_New_1"),
        f"code={created['code']} mode={created['mode']} content={created['content']!r}",
    )

    for label, bad in (
        ("slash plus equals", "re_/+/=="),
        ("newline", "re_x\nDATABASE_URL=postgres://evil"),
        ("whitespace", " "),
        ("dollar", "re_$HOME_x"),
    ):
        base = b"APP=1\n"
        failed = run_resend_upsert(block, base, bad, mode=0o644)
        secret_quiet = True if bad.strip() == "" else _quiet(failed, bad)
        add(
            f"invalid RESEND_API_KEY ({label}) leaves .env unchanged",
            failed["code"] != 0
            and failed["content"] == base
            and failed["mode"] == 0o644
            and secret_quiet
            and "malformed" in failed["stderr"]
            and ".resend.tmp" not in failed["names"],
            f"code={failed['code']} mode={failed['mode']} content={failed['content']!r} stderr={failed['stderr']!r} {_leak(failed, bad)}",
        )

    wiped = run_resend_upsert(
        block,
        b"SECRET=keep\n",
        "re_New_1",
        mode=0o644,
        prefix="awk() { printf 'WIPED\\n'; return 2; }\n",
    )
    add(
        "a failed awk does not replace .env",
        wiped["code"] != 0
        and wiped["content"] == b"SECRET=keep\n"
        and wiped["mode"] == 0o644
        and b"WIPED" not in (wiped["content"] or b"")
        and _quiet(wiped, "re_New_1"),
        f"code={wiped['code']} mode={wiped['mode']} content={wiped['content']!r} stderr={wiped['stderr']!r} names={wiped['names']}",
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
