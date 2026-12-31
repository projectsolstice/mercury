#!/usr/bin/env python3
"""Gate Mercury glibc/Mesa bumps against kuiper's nixpkgs-unstable ABI contract.

Checks enforced against a candidate Mercury rootfs:
1. Host glibc version <= nixpkgs-unstable glibc version (so dlopen() of host
   Mesa/Vulkan ICDs from kuiper-installed binaries never fails with
   `GLIBC_2.XX not found`).
2. Host Mesa Vulkan ICDs either carry `-Bsymbolic` (DT_SYMBOLIC / DF_SYMBOLIC /
   DF_1_SYMBOLIC) or hide all `LLVM*` / `_ZN4llvm*` symbols so store-linked
   binaries carrying their own LLVM/shaderc never collide with host Mesa.
3. Optional live container smoke test (`--run-in-rootfs`): executes a
   kuiper-fetched Vulkan binary (`vulkaninfo --summary`) inside the candidate
   rootfs against host Lavapipe (`lvp_icd.x86_64.json`).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request

DEFAULT_CATALOG_URL = (
    "https://github.com/projectsolstice/kuiper/releases/download/"
    "catalog-latest/catalog.json.zst"
)

GLIBC_VER_RE = re.compile(r"GLIBC_(\d+)\.(\d+)(?:\.(\d+))?")
VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")

LIBC_CANDIDATES = (
    "usr/lib/x86_64-linux-gnu/libc.so.6",
    "usr/lib64/libc.so.6",
    "usr/lib/libc.so.6",
)

ICD_DIRS = (
    "usr/share/vulkan/icd.d",
    "usr/lib/x86_64-linux-gnu/GL/default/share/vulkan/icd.d",
    "usr/lib/x86_64-linux-gnu/GL/default/vulkan/icd.d",
)

HOST_GPU_LIB_DIRS = (
    "usr/lib/x86_64-linux-gnu",
    "usr/lib/x86_64-linux-gnu/GL/default/lib",
    "usr/lib64",
    "usr/lib",
)

REQUIRED_HOST_GPU_LIBS = (
    "libvulkan.so.1",
    "libEGL.so.1",
    "libGL.so.1",
)


def parse_version(text: str) -> tuple[int, int, int]:
    """Parse a semantic/glibc version string like '2.42' or '2.42-51'."""
    match = VERSION_RE.search(text)
    if not match:
        raise ValueError(f"cannot parse version from {text!r}")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))


def format_version(ver: tuple[int, int, int]) -> str:
    if ver[2] == 0:
        return f"{ver[0]}.{ver[1]}"
    return f"{ver[0]}.{ver[1]}.{ver[2]}"


def max_glibc_version_from_text(text: str) -> tuple[int, int, int] | None:
    """Return the highest GLIBC_X.Y[.Z] version found in readelf/symbol text."""
    versions = [
        (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
        for m in GLIBC_VER_RE.finditer(text)
    ]
    return max(versions) if versions else None


def resolve_in_rootfs(rootfs: Path, path_in_root: str) -> Path | None:
    """Resolve an absolute path inside `rootfs`, following symlinks safely within `rootfs`."""
    cur = rootfs / path_in_root.lstrip("/")
    for _ in range(40):
        if not cur.exists() and not cur.is_symlink():
            return None
        if cur.is_symlink():
            target = os.readlink(cur)
            if os.path.isabs(target):
                cur = rootfs / target.lstrip("/")
            else:
                cur = (cur.parent / target).resolve()
                try:
                    cur.relative_to(rootfs.resolve())
                except ValueError:
                    return None
        else:
            return cur
    return None


def find_host_libc(rootfs: Path) -> Path:
    for rel in LIBC_CANDIDATES:
        resolved = resolve_in_rootfs(rootfs, rel)
        if resolved and resolved.is_file():
            return resolved
    raise FileNotFoundError(f"host libc.so.6 not found in {rootfs}")


def find_host_lib(rootfs: Path, soname: str) -> Path | None:
    for d in HOST_GPU_LIB_DIRS:
        resolved = resolve_in_rootfs(rootfs, f"{d}/{soname}")
        if resolved and resolved.is_file():
            return resolved
    return None


def extract_glibc_version(elf_path: Path) -> tuple[int, int, int]:
    """Extract the highest GLIBC_X.Y version defined or required by an ELF object."""
    if shutil.which("readelf"):
        proc = subprocess.run(
            ["readelf", "-V", "-W", str(elf_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            ver = max_glibc_version_from_text(proc.stdout)
            if ver is not None:
                return ver
    # Fallback: scan ASCII GLIBC_X.Y strings directly in ELF bytes.
    raw = elf_path.read_bytes().decode("latin-1", errors="ignore")
    ver = max_glibc_version_from_text(raw)
    if ver is None:
        raise RuntimeError(f"no GLIBC_X.Y version symbols found in {elf_path}")
    return ver


def has_symbolic_binding(dynamic_output: str) -> bool:
    """Check `readelf -d` output for DT_SYMBOLIC, DF_SYMBOLIC, or DF_1_SYMBOLIC."""
    for line in dynamic_output.splitlines():
        if "(SYMBOLIC)" in line:
            return True
        if ("(FLAGS)" in line or "(FLAGS_1)" in line) and "SYMBOLIC" in line:
            return True
    return False


def exported_llvm_symbols(dynsym_output: str) -> list[str]:
    """Return any globally exported default-visibility LLVM symbols from `readelf --dyn-syms -W`."""
    leaked: list[str] = []
    for line in dynsym_output.splitlines():
        parts = line.split()
        # Typical readelf --dyn-syms -W row:
        # Num: Value Size Type Bind Vis Ndx Name
        if len(parts) < 8 or not parts[0].endswith(":"):
            continue
        bind, vis, ndx, name = parts[4], parts[5], parts[6], parts[7]
        if bind not in ("GLOBAL", "WEAK") or vis != "DEFAULT" or ndx == "UND":
            continue
        base_name = name.split("@", 1)[0]
        if base_name.startswith(("LLVM", "_ZN4llvm")):
            leaked.append(base_name)
    return leaked


def check_mesa_llvm_isolation(elf_path: Path) -> tuple[bool, str]:
    """Verify a Mesa driver/ICD has -Bsymbolic or hides all LLVM symbols."""
    if not shutil.which("readelf"):
        return True, "readelf unavailable; skipped ELF symbol check"
    dyn = subprocess.run(
        ["readelf", "-d", "-W", str(elf_path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    if has_symbolic_binding(dyn):
        return True, "has DT_SYMBOLIC/DF_SYMBOLIC"
    syms = subprocess.run(
        ["readelf", "--dyn-syms", "-W", str(elf_path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    leaked = exported_llvm_symbols(syms)
    if leaked:
        sample = ", ".join(leaked[:5])
        return (
            False,
            f"missing -Bsymbolic and exports {len(leaked)} global LLVM symbols (e.g. {sample})",
        )
    return True, "no global LLVM symbols exported"


def discover_vulkan_icds(rootfs: Path) -> list[tuple[Path, Path]]:
    """Return `(manifest_path, resolved_so_path)` pairs for Vulkan ICDs in `rootfs`."""
    found: list[tuple[Path, Path]] = []
    seen_manifests: set[str] = set()
    for rel_dir in ICD_DIRS:
        d = rootfs / rel_dir
        if not d.is_dir():
            continue
        for manifest in sorted(d.glob("*.json")):
            if manifest.name in seen_manifests:
                continue
            data = json.loads(manifest.read_text(encoding="utf-8"))
            lib = data.get("ICD", {}).get("library_path", "")
            if not lib:
                continue
            if os.path.isabs(lib):
                resolved = resolve_in_rootfs(rootfs, lib)
            elif "/" in lib:
                rel = os.path.normpath(os.path.join(rel_dir, lib))
                resolved = resolve_in_rootfs(rootfs, rel)
            else:
                resolved = find_host_lib(rootfs, lib)
            if resolved and resolved.is_file():
                seen_manifests.add(manifest.name)
                found.append((manifest, resolved))
    return found


def fetch_nixpkgs_glibc_version(catalog_source: str) -> tuple[int, int, int]:
    """Load kuiper's `catalog.json.zst` (URL or local path) and return nixpkgs glibc version."""
    if catalog_source.startswith(("https://", "http://")):
        with urllib.request.urlopen(catalog_source, timeout=60) as resp:
            compressed = resp.read()
    else:
        compressed = Path(catalog_source).read_bytes()

    proc = subprocess.run(
        ["zstd", "-dc"],
        input=compressed,
        capture_output=True,
        check=True,
    )
    catalog = json.loads(proc.stdout.decode("utf-8"))
    for attr in ("glibc", "glibc_multi"):
        entry = catalog.get(attr)
        if isinstance(entry, dict) and entry.get("version"):
            return parse_version(str(entry["version"]))
    raise KeyError("neither 'glibc' nor 'glibc_multi' found in kuiper catalog")


def check_glibc_compatibility(
    host_glibc: tuple[int, int, int],
    nixpkgs_glibc: tuple[int, int, int],
    max_icd_glibc: tuple[int, int, int] | None = None,
) -> list[str]:
    """Return failure messages if host glibc exceeds nixpkgs-unstable glibc."""
    errors: list[str] = []
    if nixpkgs_glibc < host_glibc:
        errors.append(
            f"host glibc {format_version(host_glibc)} > nixpkgs-unstable glibc "
            f"{format_version(nixpkgs_glibc)}: kuiper binaries will fail to dlopen() "
            "host Mesa/Vulkan ICDs"
        )
    if max_icd_glibc is not None and nixpkgs_glibc < max_icd_glibc:
        errors.append(
            f"host Vulkan ICD requires glibc {format_version(max_icd_glibc)} > "
            f"nixpkgs-unstable glibc {format_version(nixpkgs_glibc)}"
        )
    return errors


def run_live_rootfs_smoke(rootfs: Path, *, sudo: bool = False) -> None:
    """Run a kuiper-fetched Vulkan binary inside `rootfs` against host Lavapipe."""
    lvp_candidates = [
        manifest
        for manifest, _ in discover_vulkan_icds(rootfs)
        if "lvp" in manifest.name
    ]
    if not lvp_candidates:
        raise RuntimeError("no Lavapipe (lvp_icd) Vulkan manifest found in rootfs")
    icd_in_guest = "/" + lvp_candidates[0].relative_to(rootfs).as_posix()

    cmd = [
        *(["sudo"] if sudo else []),
        "podman",
        "run",
        "--rm",
        "--rootfs",
        f"{rootfs}:O",
        "-e",
        f"VK_ICD_FILENAMES={icd_in_guest}",
        "-e",
        "HOME=/tmp/kuiper-smoke-home",
        "bash",
        "-euo",
        "pipefail",
        "-c",
        (
            "mkdir -p /tmp/kuiper-smoke-home /var/nix/store && "
            "ln -sfn /var/nix/store /nix/store 2>/dev/null || true; "
            "chmod 1777 /var/nix/store && "
            "kuiper run vulkan-tools -- vulkaninfo --summary"
        ),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"live store-linked Vulkan smoke test failed:\n{detail}")
    if "llvmpipe" not in proc.stdout.lower() and "vulkan" not in proc.stdout.lower():
        raise RuntimeError(f"unexpected vulkaninfo output:\n{proc.stdout}")


def run_abi_smoke(
    rootfs: Path,
    *,
    check_nixpkgs: bool = True,
    catalog_url: str = DEFAULT_CATALOG_URL,
    run_in_rootfs: bool = False,
    sudo: bool = False,
) -> int:
    errors: list[str] = []

    libc = find_host_libc(rootfs)
    host_glibc = extract_glibc_version(libc)
    print(f"Host glibc ({libc.relative_to(rootfs)}): {format_version(host_glibc)}")

    for lib in REQUIRED_HOST_GPU_LIBS:
        found = find_host_lib(rootfs, lib)
        if found is None:
            errors.append(f"missing required host GPU library: {lib}")
        else:
            print(f"Host GPU lib OK: {lib} -> {found.relative_to(rootfs)}")

    icds = discover_vulkan_icds(rootfs)
    if not icds:
        errors.append("no host Vulkan ICD manifests found in rootfs")

    max_icd_glibc: tuple[int, int, int] | None = None
    for manifest, so_path in icds:
        icd_glibc = extract_glibc_version(so_path)
        if max_icd_glibc is None or icd_glibc > max_icd_glibc:
            max_icd_glibc = icd_glibc
        ok, detail = check_mesa_llvm_isolation(so_path)
        status = "OK" if ok else "FAIL"
        print(
            f"Vulkan ICD {status}: {manifest.name} -> {so_path.name} "
            f"(glibc <= {format_version(icd_glibc)}, {detail})"
        )
        if not ok:
            errors.append(f"{so_path.name}: {detail}")

    if check_nixpkgs:
        nixpkgs_glibc = fetch_nixpkgs_glibc_version(catalog_url)
        print(f"nixpkgs-unstable glibc: {format_version(nixpkgs_glibc)}")
        errors.extend(check_glibc_compatibility(host_glibc, nixpkgs_glibc, max_icd_glibc))

    if run_in_rootfs and not errors:
        print("Running live store-linked Vulkan smoke test (kuiper + host Lavapipe)...")
        try:
            run_live_rootfs_smoke(rootfs, sudo=sudo)
            print("PASS: live store-linked Vulkan smoke test succeeded")
        except Exception as exc:
            errors.append(str(exc))

    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1

    print("PASS: Mercury glibc / GPU ABI smoke checks passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify Mercury host glibc/Mesa/Vulkan ABI compatibility with kuiper."
    )
    parser.add_argument("rootfs", type=Path, help="Path to unpacked Mercury rootfs")
    parser.add_argument(
        "--catalog-url",
        default=os.environ.get("KUIPER_CATALOG_URL", DEFAULT_CATALOG_URL),
        help="kuiper catalog.json.zst URL or local file path",
    )
    parser.add_argument(
        "--skip-nixpkgs",
        action="store_true",
        help="Skip fetching kuiper's nixpkgs-unstable catalog",
    )
    parser.add_argument(
        "--run-in-rootfs",
        action="store_true",
        help="Execute a live store-linked Vulkan binary inside the rootfs via podman",
    )
    parser.add_argument(
        "--sudo",
        action="store_true",
        help="Invoke podman with sudo for --run-in-rootfs",
    )
    ns = parser.parse_args(argv)
    return run_abi_smoke(
        ns.rootfs,
        check_nixpkgs=not ns.skip_nixpkgs,
        catalog_url=ns.catalog_url,
        run_in_rootfs=ns.run_in_rootfs,
        sudo=ns.sudo,
    )


if __name__ == "__main__":
    sys.exit(main())
