"""Limit the native Codex process to the bundled executable and explicit inputs."""

from pathlib import Path


def validate_home(home: Path) -> None:
    for name in ("config.toml", "auth.json"):
        path = home / name
        if not path.is_file() or path.is_symlink():
            raise ValueError("A regular Codex configuration and login file are required")


def restricted_command(binary: Path, home: Path, work: Path) -> list[str]:
    validate_home(home)
    args = ["/usr/bin/setpriv", "--no-new-privs", "--landlock-access", "fs"]

    def allow(path: Path, rights: str) -> None:
        args.extend(["--landlock-rule", f"path-beneath:{rights}:{path}"])

    allow(binary, "read-file,execute")
    host = binary.with_name("codex-code-mode-host")
    if host.is_file():
        allow(host, "read-file,execute")
    allow(
        work,
        "read-file,read-dir,write-file,truncate,remove-dir,remove-file,make-dir,make-reg,make-sock,make-sym,refer",
    )
    for filename in ("auth.json", "config.toml"):
        source = home / filename
        allow(source, "read-file")
        (work / filename).symlink_to(source)
    for name in (
        "/etc/hosts",
        "/etc/resolv.conf",
        "/etc/nsswitch.conf",
        "/etc/localtime",
        "/etc/ssl/certs",
        "/dev/urandom",
        "/dev/random",
        "/etc/machine-id",
    ):
        path = Path(name)
        if path.exists():
            allow(path, "read-file,read-dir" if path.is_dir() else "read-file")
    allow(Path("/dev/null"), "read-file,write-file")
    return [*args, "--", str(binary)]
