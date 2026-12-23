"""Containerized BuildStream 2 runner and GHCR cache proxy lifecycle."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

from tools.solstice_build.config import ImageConfig

CACHE_PROXY_NAME = "bst-cache-proxy"
SIGNING_OPT_RE = re.compile(r"(?:^|\s)(?:-o|--option)\s+secure_boot_signing\s+(?:true|false)(?:\s|$)")


def build_bst_flags(env: dict[str, str] | None = None) -> list[str]:
    env = os.environ if env is None else env
    override = env.get("BST_FLAGS_OVERRIDE", "")
    raw = override if override else env.get("BST_FLAGS", "")
    flags = shlex.split(raw) if raw else []
    if not override:
        if "--no-interactive" not in flags:
            flags.append("--no-interactive")
        joined = " ".join(flags)
        if not SIGNING_OPT_RE.search(joined):
            signing = env.get("BUILD_SECURE_BOOT_SIGNING", "false")
            flags.extend(["-o", "secure_boot_signing", signing])
    return flags


def run_bst(
    args: list[str],
    config: ImageConfig,
    *,
    capture: bool = False,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    effective_env = os.environ if env is None else {**os.environ, **env}
    runner = effective_env.get("BST_RUNNER", "")
    if runner:
        return subprocess.run(
            [runner, *args],
            cwd=config.root,
            env=effective_env,
            check=False,
            text=True,
            stdout=subprocess.PIPE if capture else None,
        )

    flags = build_bst_flags(effective_env)
    cache_dir = Path.home() / ".cache/buildstream"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        "podman", "run", "--rm", "--privileged", "--pids-limit=-1",
        "--device", "/dev/fuse", "--network=host",
        "-v", f"{config.root}:/src:rw", "-w", "/src",
        "-v", f"{cache_dir}:/root/.cache/buildstream:rw",
        config.bst2_image,
        "bash", "-c", 'exec bst --colors "$@"', "--",
        *flags, *args,
    ]
    return subprocess.run(
        cmd,
        cwd=config.root,
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    )


def cache_proxy(action: str, config: ImageConfig) -> int:
    if action == "stop":
        log_dest = os.environ.get("CACHE_PROXY_LOG", "")
        if log_dest:
            Path(log_dest).parent.mkdir(parents=True, exist_ok=True)
            with open(log_dest, "w", encoding="utf-8") as fh:
                subprocess.run(["podman", "logs", CACHE_PROXY_NAME], stdout=fh, stderr=subprocess.STDOUT, check=False)
        subprocess.run(["podman", "rm", "-f", CACHE_PROXY_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return 0

    if action != "start":
        print("usage: cache-proxy [start|stop]", file=sys.stderr)
        return 2

    store = Path(os.environ.get("CACHE_PROXY_STORE", str(Path.home() / f".cache/{config.name}-bst-cache-proxy")))
    bst_cache = Path.home() / ".cache/buildstream"
    store.mkdir(parents=True, exist_ok=True)
    bst_cache.mkdir(parents=True, exist_ok=True)
    subprocess.run(["podman", "rm", "-f", CACHE_PROXY_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    env_flags = [
        "-e", f"CACHE_REPO={config.cache_repo}",
        "-e", f"CACHE_PUSH={os.environ.get('CACHE_PUSH', '0')}",
        "-e", "REGISTRY_USER",
        "-e", "REGISTRY_TOKEN",
        "-e", "CACHE_SOURCE",
        "-e", f"UPSTREAMS={os.environ.get('UPSTREAMS', 'https://gbm.gnome.org:11003,https://cache.freedesktop-sdk.io:11001')}",
        "-e", "USED_LOG=/store/used.log",
    ]
    res = subprocess.run(
        [
            "podman", "run", "-d", "--name", CACHE_PROXY_NAME,
            "--security-opt", "label=disable", "--network=host",
            "-v", f"{bst_cache}:/bstcache:ro",
            "-v", f"{store}:/store",
            "-v", f"{config.root / 'scripts'}:/scripts:ro",
            *env_flags,
            config.bst2_image,
            "python3", "/scripts/bst_ghcr_cache.py",
        ],
        stdout=subprocess.DEVNULL,
        check=False,
    )
    if res.returncode != 0:
        return res.returncode

    for _ in range(120):
        logs = subprocess.run(["podman", "logs", CACHE_PROXY_NAME], capture_output=True, text=True, check=False)
        combined = (logs.stdout or "") + (logs.stderr or "")
        if "serving on" in combined:
            print(combined, end="")
            return 0
        ps = subprocess.run(
            ["podman", "ps", "-q", "--filter", f"name=^{CACHE_PROXY_NAME}$", "--filter", "status=running"],
            capture_output=True, text=True, check=False,
        )
        if not (ps.stdout or "").strip():
            print(combined, file=sys.stderr, end="")
            return 1
        time.sleep(1)

    logs = subprocess.run(["podman", "logs", CACHE_PROXY_NAME], capture_output=True, text=True, check=False)
    print((logs.stdout or "") + (logs.stderr or ""), file=sys.stderr, end="")
    print("cache proxy did not start within 120s", file=sys.stderr)
    return 1


def test_cache_proxy(config: ImageConfig) -> int:
    return subprocess.run(
        [
            "podman", "run", "--rm", "--security-opt", "label=disable", "--network=none",
            "-v", f"{config.root / 'scripts'}:/scripts:ro",
            "-v", f"{config.root / 'tests'}:/tests:ro",
            "-e", "PYTHONPATH=/scripts",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
            config.bst2_image,
            "python3", "-m", "unittest", "/tests/integration_bst_ghcr_cache.py",
        ],
        cwd=config.root,
        check=False,
    ).returncode
