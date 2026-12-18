"""The launcher must start with the README's setup: `cp .env.example .env`, edit the identity, run."""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_launcher(tmp_path, env_text):
    work = tmp_path / "repo"
    work.mkdir()
    shutil.copy(ROOT / "run_app.sh", work / "run_app.sh")
    (work / ".env").write_text(env_text)
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    stub = stub_dir / "streamlit"                     # stand-in that reports what it was given
    stub.write_text('#!/usr/bin/env bash\necho "STREAMLIT $*"\n')
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{stub_dir}:{os.environ['PATH']}"}
    env.pop("EDGAR_IDENTITY", None)
    return subprocess.run(["bash", str(work / "run_app.sh")], capture_output=True, text=True, env=env,
                          cwd=work, timeout=30)


def test_launcher_starts_with_the_example_env_file(tmp_path):
    example = (ROOT / ".env.example").read_text()
    res = _run_launcher(tmp_path, example.replace("Your Name your.email@example.com", "Jane Doe jane@example.com"))
    assert res.returncode == 0, res.stderr
    assert "STREAMLIT run atlas/ui/app.py" in res.stdout
    assert "command not found" not in res.stderr


def test_config_reads_env_file_from_project_root_whatever_the_working_directory(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "atlas", repo / "atlas", ignore=shutil.ignore_patterns("__pycache__"))
    (repo / ".env").write_text('EDGAR_IDENTITY="Jane Doe jane@example.com"\n')
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("EDGAR_IDENTITY", "SEC_USER_AGENT")}
    env["PYTHONPATH"] = str(repo)
    res = subprocess.run(["python", "-c", "from atlas.config import SETTINGS; print(SETTINGS.sec_user_agent)"],
                         capture_output=True, text=True, env=env, cwd=elsewhere, timeout=60)
    assert res.stdout.strip() == "Jane Doe jane@example.com", res.stderr


def test_environment_variables_override_the_env_file(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "atlas", repo / "atlas", ignore=shutil.ignore_patterns("__pycache__"))
    (repo / ".env").write_text('EDGAR_IDENTITY="From File file@example.com"\n')
    env = {**os.environ, "PYTHONPATH": str(repo), "EDGAR_IDENTITY": "From Host host@example.org"}
    res = subprocess.run(["python", "-c", "from atlas.config import SETTINGS; print(SETTINGS.sec_user_agent)"],
                         capture_output=True, text=True, env=env, cwd=tmp_path, timeout=60)
    assert res.stdout.strip() == "From Host host@example.org", res.stderr
