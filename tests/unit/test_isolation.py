"""Use synthetic files to exercise actual kernel enforcement without credentials."""

import subprocess
from pathlib import Path

import pytest

from services.agent_gateway.providers.isolation import restricted_command


def test_landlock(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    for name in ("config.toml", "auth.json", "private"):
        (home / name).write_text("synthetic")
    binary = Path("/usr/bin/cat")
    args = restricted_command(binary, home, work)
    # The test utility is dynamically linked. Bundled Codex is static on Linux x86_64.
    args[-2:-2] = ["--landlock-rule", "path-beneath:read-file,execute:/usr/lib"]
    assert (
        subprocess.run([*args, work / "config.toml"], capture_output=True, check=True).stdout
        == b"synthetic"
    )
    assert (
        subprocess.run([*args, home / "private"], capture_output=True, check=False).returncode != 0
    )
    assert (
        subprocess.run(
            [*args[:-1], "/bin/sh", "-c", "exit 0"], capture_output=True, check=False
        ).returncode
        != 0
    )


def test_missing_credentials(tmp_path):
    with pytest.raises(ValueError):
        restricted_command(Path("/usr/bin/cat"), tmp_path, tmp_path)
