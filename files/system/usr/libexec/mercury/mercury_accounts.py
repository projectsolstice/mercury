"""Account detection shared by first-boot setup and completion."""

from pathlib import Path

DEFAULT_HOMED_DIR = Path("/var/lib/systemd/home")
DEFAULT_PASSWD = Path("/etc/passwd")


def has_human_user(homed_dir: Path = DEFAULT_HOMED_DIR, passwd_path: Path = DEFAULT_PASSWD) -> bool:
    if homed_dir.is_dir() and any(e.name.endswith(".identity") and e.is_file() for e in homed_dir.iterdir()):
        return True
    try:
        lines = passwd_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        parts = line.split(":")
        if len(parts) >= 7 and parts[2].isdigit():
            uid, shell = int(parts[2]), parts[6].strip()
            if 1000 <= uid < 60000 and not shell.endswith(("/nologin", "/false")):
                return True
    return False
