"""docker/agent-shell-limits.sh: the CPU and wall-clock limits on the shell commands an agent runs.

pi runs each agent command as `/bin/bash -c <command>` with BASH_ENV set by the image, so the script
is sourced first. It applies only when the parent is the agent's node process; the tests force it.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "agent-shell-limits.sh"
BASH = next((b for b in ("/usr/local/bin/bash", "/opt/homebrew/bin/bash", shutil.which("bash")) if b and Path(b).exists()
             and subprocess.run([b, "-c", "((BASH_VERSINFO[0] >= 4))"]).returncode == 0), None)
pytestmark = pytest.mark.skipif(BASH is None or shutil.which("timeout") is None, reason="needs bash >= 4 and GNU timeout")


def run(command, force=True, **limits):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AGENT_", "SDRF_SHELL"))}
    env["BASH_ENV"] = str(SCRIPT)
    env["SDRF_SHELL_INNER"] = BASH  # the image runs /bin/bash; here the bash under test
    if force:
        env["SDRF_SHELL_LIMIT_FORCE"] = "1"
    env.update({k: str(v) for k, v in limits.items()})
    return subprocess.run([BASH, "-c", command], env=env, capture_output=True, text=True, timeout=60)


def test_output_and_exit_status_pass_through():
    r = run('x="a b"; echo "$x" \'q\'; echo err >&2; exit 3')
    assert r.returncode == 3 and r.stdout == "a b q\n" and r.stderr == "err\n"


def test_a_command_over_the_wall_clock_limit_is_stopped_with_a_message():
    r = run("sleep 20", AGENT_WALL_SECONDS=1)
    assert r.returncode == 124
    assert "stopped after 1 s" in r.stderr and "pdftotext" in r.stderr


def test_a_busy_loop_over_the_cpu_limit_is_stopped_with_a_message():
    r = run(f'{sys.executable} -c "while True: pass"', AGENT_CPU_SECONDS=1, AGENT_WALL_SECONDS=30)
    assert r.returncode != 0
    assert "CPU" in r.stderr


def test_no_limit_outside_an_agent_command():
    r = run("sleep 2; echo done", force=False, AGENT_WALL_SECONDS=1)
    assert r.returncode == 0 and r.stdout == "done\n"


def test_nested_bash_is_not_wrapped_twice():
    r = run(f"{BASH} -c 'echo inner'", AGENT_WALL_SECONDS=5)
    assert r.returncode == 0 and r.stdout == "inner\n"
