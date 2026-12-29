"""load_env.py (SessionStart), copied into a project (test_plugin.py has the plugin): env.sh reaches every Bash command, once, and never blocks."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "load_env.py"
PAYLOAD = (Path(__file__).parent / "payloads" / "SessionStart.json").read_text(encoding="utf-8")


def run(project: Path, env_file: Path | None) -> subprocess.CompletedProcess[str]:
    hooks = project / ".claude" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    for name in ("load_env.py", "_hooklib.py"):
        shutil.copy(HOOK.parent / name, hooks)
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_ENV_FILE"}
    env["CLAUDE_PROJECT_DIR"] = str(project)
    if env_file is not None:
        env["CLAUDE_ENV_FILE"] = str(env_file)
    return subprocess.run([sys.executable, str(hooks / HOOK.name)], input=PAYLOAD, capture_output=True, text=True, env=env, check=False)


def project(tmp_path: Path) -> Path:
    root = tmp_path / "my project"  # a space, as in many Windows paths
    (root / ".claude").mkdir(parents=True)
    (root / ".claude" / "env.sh").write_text("echo noisy\nrun_x() { echo from-env; }\n", encoding="utf-8")
    return root


def test_functions_are_available_silently_and_once(tmp_path: Path) -> None:
    root, env_file = project(tmp_path), tmp_path / "env"
    for _ in range(2):  # startup, then resume
        assert run(root, env_file).returncode == 0
    assert env_file.read_text(encoding="utf-8").count("source ") == 1
    bash = shutil.which("bash") or "bash"
    out = subprocess.run([bash, "-c", f". '{env_file.as_posix()}'; run_x"], capture_output=True, text=True, check=False)
    assert out.stdout == "from-env\n"


def test_no_env_sh_or_no_env_file_is_a_no_op(tmp_path: Path) -> None:
    env_file = tmp_path / "env"
    assert run(tmp_path, env_file).returncode == 0
    assert not env_file.exists()
    assert run(project(tmp_path), None).returncode == 0


def test_payload_event_matches_settings_template() -> None:
    settings = json.loads((HOOK.parents[1] / "templates" / "settings.json.template").read_text(encoding="utf-8"))
    commands = [h["command"] for m in settings["hooks"][json.loads(PAYLOAD)["hook_event_name"]] for h in m["hooks"]]
    assert any(HOOK.name in c for c in commands)
