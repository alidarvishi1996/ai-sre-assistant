"""Check Git's real ignore semantics without touching the developer's repository."""

import subprocess
from pathlib import Path


def test_git_exclusions(tmp_path):
    root = Path(__file__).resolve().parents[2]
    gitdir = tmp_path / "test.git"
    subprocess.run(["git", "init", "-q", "--bare", str(gitdir)], check=True)
    private = [
        ".env",
        ".env.telegram",
        ".env.production",
        ".env.telegram.bak",
        "config.prod.toml",
        "captures/answer.json",
        "screenshots/test.jpg",
        "response-private.json",
        ".venv-bot/bin/python",
        "config.toml",
        ".codex/auth.json",
        "secrets.yaml",
        "tmp/live.json",
        ".venv/bin/python",
        "server.log",
        "test.key",
        "credentials.json",
        "kubeconfig.yaml",
        "test.kubeconfig.yaml",
        "kubeconfig.json",
    ]
    public = [
        "uv.lock",
        "README.md",
        "scripts/init_env.py",
        "SECURITY.md",
        "pyproject.toml",
        "config.example.toml",
        ".env.example",
        ".env.telegram.example",
    ]
    check = subprocess.run(
        [
            "git",
            f"--git-dir={gitdir}",
            f"--work-tree={root}",
            "-c",
            "core.excludesFile=/dev/null",
            "check-ignore",
            "--no-index",
            "--stdin",
        ],
        input="\n".join(private + public) + "\n",
        check=True,
        capture_output=True,
        text=True,
        cwd=root,
    )
    assert set(check.stdout.splitlines()) == set(private)


def test_local_setup_is_private_and_idempotent(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from scripts.init_env import initialize
    from services.agent_gateway.config import Settings

    root = Path(__file__).resolve().parents[2]
    for name in (".env.example", ".env.telegram.example"):
        (tmp_path / name).write_bytes((root / name).read_bytes())
    initialize(tmp_path)
    state = {p: p.read_bytes() for p in (tmp_path / ".env", tmp_path / ".env.telegram")}
    initialize(tmp_path)
    for path, initial in state.items():
        assert initial == path.read_bytes()
        assert path.stat().st_mode & 0o077 == 0
    key = next(
        line.split("=", 1)[1]
        for line in (tmp_path / ".env").read_text().splitlines()
        if line.startswith("AGENT_GATEWAY_API_KEY=")
    )
    assert len(key) >= 32 and key not in capsys.readouterr().out
    assert Settings(agent_gateway_api_key=key).agent_gateway_api_key.get_secret_value() == key


def test_local_markdown_links():
    import re

    root = Path(__file__).resolve().parents[2]
    for source in [*root.glob("*.md"), *(root / "docs").rglob("*.md")]:
        for link in re.findall(r"\]\(([^)#]+)", source.read_text()):
            if "://" not in link:
                assert (source.parent / link).is_file(), (source, link)
