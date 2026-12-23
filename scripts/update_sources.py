#!/usr/bin/env python3
"""Move source pins to their newest upstream versions per updates.toml."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
GBM = "gnome-build-meta.bst"
FDSDK = "freedesktop-sdk.bst"
PLUGINS_COMMUNITY = "plugins/buildstream-plugins-community.bst"
ALSA_UTILS = "hardware/alsa-utils.bst"
HOOKS = ("junctions",)

SHA40 = re.compile(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])")
SHA256 = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
DESCRIBE = re.compile(r"^(?P<tag>.+)-(?P<count>[0-9]+)-g(?P<sha>[0-9a-f]{40})$")
PATCHED = re.compile(r"^\s*- kind:\s*(patch|patch_queue)\s*$", re.MULTILINE)
TRACK_FAILURE = re.compile(r"\[\s*track:(?P<element>\S+\.bst)\s*\]\s+FAILURE")
NESTED_KINDS = {"cargo2", "registry", "go_module", "gen_cargo_lock", "local", "patch", "patch_queue"}
IMMUTABLE_KINDS = {"tar", "remote", "zip", "anitya"}

GBM_API = "https://gitlab.gnome.org/api/v4/projects/GNOME%2Fgnome-build-meta"
FDSDK_API = "https://gitlab.com/api/v4/projects/freedesktop-sdk%2Ffreedesktop-sdk"


class UpdateError(Exception):
    pass


class DeferredUpdate(Exception):
    def __init__(self, old: str, new: str, age_days: float, min_age_days: int) -> None:
        self.old, self.new, self.age_days, self.min_age_days = old, new, age_days, min_age_days
        summary = f"{old} -> {new}" if old and new else "update"
        super().__init__(f"{summary} is {age_days:.1f}d old (needs {min_age_days}d)")


class TrackError(subprocess.CalledProcessError):
    failed: set[str] = set()


@dataclass(frozen=True)
class Release:
    repo: str = ""
    pattern: str = ""
    replacement: str = ""
    query: str = ".tag_name"
    endpoint: str = "releases/latest"
    tag_pattern: str = r"v[0-9]+\.[0-9]+\.[0-9]+"
    generator: str = ""
    feed: str = ""
    feed_pattern: str = ""
    urls: int = 1
    link: str = ""


ALSA_FEED = Release(
    pattern=r"alsa-utils-(?P<version>[0-9.]+)\.tar", replacement="alsa-utils-{version}.tar",
    tag_pattern=r"[0-9]+(?:\.[0-9]+){2,3}", feed="https://www.alsa-project.org/files/pub/utils/",
    feed_pattern=r"alsa-utils-(?P<version>[0-9]+(?:\.[0-9]+){2,3})\.tar\.bz2")


@dataclass(frozen=True)
class Entry:
    group: str = ""
    follows: str = ""
    pinned: str = ""
    note: str = ""
    hook: str = ""
    min_age_days: int | None = None
    release: Release | None = None


@dataclass(frozen=True)
class Group:
    automerge: bool
    title: str
    min_age_days: int = 0


@dataclass(frozen=True)
class Policy:
    groups: dict[str, Group]
    elements: dict[str, Entry]

    def owners(self, group: str) -> list[str]:
        return [e for e, entry in self.elements.items() if entry.group == group]

    def followers(self, owner: str) -> list[str]:
        return [e for e, entry in self.elements.items() if entry.follows == owner]

    def files(self, owner: str) -> list[str]:
        return [f"elements/{e}" for e in (owner, *self.followers(owner))]

    def min_age_days(self, owner: str) -> int:
        entry = self.elements[owner]
        return entry.min_age_days if entry.min_age_days is not None else self.groups[entry.group].min_age_days


def load_policy(path: Path | None = None) -> Policy:
    data = tomllib.loads((path or ROOT / "updates.toml").read_text())
    groups = {n: Group(bool(g.get("automerge", False)), g.get("title", n), int(g.get("min_age_days", 0)))
              for n, g in data.pop("groups").items()}
    elements = {el: Entry(release=Release(**r) if (r := raw.pop("release", None)) is not None else None, **raw)
                for el, raw in data.items()}
    policy = Policy(groups, elements)
    validate_policy(policy)
    return policy


def validate_policy(policy: Policy) -> None:
    for name, group in policy.groups.items():
        if group.min_age_days < 0:
            raise ValueError(f"group {name}: min_age_days must be non-negative")
    for element, entry in policy.elements.items():
        kinds = [k for k in ("group", "follows", "pinned") if getattr(entry, k)]
        if len(kinds) != 1:
            raise ValueError(f"{element}: needs exactly one of group, follows, pinned (has {kinds})")
        if entry.group and entry.group not in policy.groups:
            raise ValueError(f"{element}: unknown group {entry.group!r}")
        if entry.min_age_days is not None and (not entry.group or entry.min_age_days < 0):
            raise ValueError(f"{element}: invalid min_age_days")
        if entry.follows:
            owner = policy.elements.get(entry.follows)
            if owner is None or not owner.group or not (owner.release or owner.hook):
                raise ValueError(f"{element}: invalid follows {entry.follows!r}")
        if (entry.release or entry.hook) and not entry.group:
            raise ValueError(f"{element}: release and hook need a group")
        if entry.release and entry.hook:
            raise ValueError(f"{element}: release and hook are exclusive")
        if entry.hook and entry.hook not in HOOKS:
            raise ValueError(f"{element}: unknown hook {entry.hook!r}")
        if entry.release and not entry.release.generator and not (entry.release.pattern and entry.release.replacement):
            raise ValueError(f"{element}: a release needs pattern and replacement, or a generator")


def run(*args: str, capture: bool = False) -> str:
    res = subprocess.run(args, cwd=ROOT, check=True, text=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE if capture else None)
    return res.stdout.strip() if capture else ""


def bst(*args: str) -> None:
    run(sys.executable, "-B", "-m", "tools.solstice_build", "bst", "--no-interactive", "-o", "arch", "x86_64", *args)


def track(*elements: str) -> None:
    if not elements:
        return
    args = [sys.executable, "-B", "-m", "tools.solstice_build", "bst", "--no-interactive", "-o", "arch", "x86_64", "--on-error", "continue", "source", "track", *elements]
    failed = set()
    with subprocess.Popen(args, cwd=ROOT, text=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        for line in proc.stdout:
            print(line, end="", flush=True)
            if m := TRACK_FAILURE.search(re.sub(r"\x1b\[[0-9;]*m", "", line)):
                failed.add(m["element"])
    if proc.returncode:
        err = TrackError(proc.returncode, args)
        err.failed = failed & set(elements)
        raise err


def check_patches(element: str) -> None:
    if not PATCHED.search((ROOT / "elements" / element).read_text()):
        return
    print(f"Checking local patches still apply: {element}", flush=True)
    parent = ROOT / ".source-check"
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as scratch:
        dest = Path(scratch).relative_to(ROOT) / "source"
        bst("source", "checkout", "--deps", "none", "--directory", str(dest), element)


def snapshot(paths: list[str]) -> dict[str, bytes]:
    return {p: (ROOT / p).read_bytes() for p in paths}


def restore(saved: dict[str, bytes]) -> None:
    for rel, content in saved.items():
        p = ROOT / rel
        if not p.exists() or p.read_bytes() != content:
            p.write_bytes(content)


@contextmanager
def restored_on_failure(saved: dict[str, bytes]):
    try:
        yield
    except BaseException:
        restore(saved)
        raise


@dataclass(frozen=True)
class Pin:
    kind: str
    url: str
    key: str
    value: str
    version: str


def pins(text: str) -> list[Pin]:
    out, kind, url, version = [], "", "", ""
    for line in text.splitlines():
        if m := re.match(r"^\s*-\s+kind:\s*(\S+)", line):
            kind, url, version = m[1], "", ""
        elif kind in NESTED_KINDS:
            continue
        elif m := re.match(r"^\s*-?\s*url:\s+['\"]?([^'\"\s]+)", line):
            url = m[1]
        elif url and (m := re.match(r"^\s*(ref|sha256sum|version):\s+['\"]?([^'\"\s]+)['\"]?\s*(#.*)?$", line)):
            if m[1] == "version":
                version = m[2]
            out.append(Pin(kind, url, m[1], m[2], version))
    return out


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"[0-9]+", version))


def check_pins(element: str, old: str, new: str) -> None:
    old_pins, new_pins = pins(old), pins(new)
    sums = {(p.url, p.version): p.value for p in old_pins if p.kind in IMMUTABLE_KINDS and SHA256.fullmatch(p.value)}
    for p in new_pins:
        before = sums.get((p.url, p.version))
        if p.kind in IMMUTABLE_KINDS and SHA256.fullmatch(p.value) and before and before != p.value:
            raise UpdateError(f"{element}: {p.url} {p.version}".strip() + " now serves different content")
    described = [m for p in old_pins if p.key == "ref" and (m := DESCRIBE.match(p.value))]
    old_refs = {m["sha"]: m["tag"] for m in described}
    old_tags = {m["tag"]: m["sha"] for m in described if m["count"] == "0"}
    for p in new_pins:
        m = DESCRIBE.match(p.value) if p.key == "ref" else None
        if not m:
            continue
        if m["count"] == "0" and old_tags.get(m["tag"], m["sha"]) != m["sha"]:
            raise UpdateError(f"{element}: tag {m['tag']} moved from {old_tags[m['tag']][:12]} to {m['sha'][:12]}")
        before = old_refs.get(m["sha"])
        if before and before != m["tag"] and version_key(m["tag"]) < version_key(before):
            raise UpdateError(f"{element}: commit {m['sha'][:12]} went from {before} to older tag {m['tag']}")


def substantive(old: str, new: str) -> bool:
    def ids(t: str) -> list[str]:
        return sorted(SHA40.findall(t) + SHA256.findall(t)
                      + re.findall(r"^\s*version:\s+['\"]?([^'\"\s]+)", t, re.MULTILINE)
                      + re.findall(r"^\s*-?\s*url:\s+['\"]?([^'\"\s]+)", t, re.MULTILINE))
    return ids(old) != ids(new)


def describe(value: str) -> str:
    if m := DESCRIBE.match(value):
        return m["tag"] if m["count"] == "0" else f"{m['tag']}+{m['count']} ({m['sha'][:12]})"
    if SHA40.fullmatch(value):
        return value[:12]
    return f"sha256:{value[:12]}" if SHA256.fullmatch(value) else value


def git_ref(value: str) -> str:
    return (m["tag"] if m["count"] == "0" else m["sha"]) if (m := DESCRIBE.match(value)) else value


def git_sha(value: str) -> str:
    if m := DESCRIBE.match(value):
        return m["sha"]
    return value if SHA40.fullmatch(value) else ""


def parse_timestamp(raw: str) -> datetime:
    value = raw.strip()
    if not value:
        raise UpdateError("Empty timestamp from upstream API")
    dt = datetime.fromisoformat(value)
    return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt).astimezone(timezone.utc)


def github_release_timestamp(repo: str, tag: str) -> datetime:
    for endpoint, jq in ((f"repos/{repo}/releases/tags/{tag}", ".published_at // .created_at // empty"),
                         (f"repos/{repo}/commits/{tag}", ".commit.committer.date // empty")):
        try:
            if raw := run("gh", "api", endpoint, "--jq", jq, capture=True):
                return parse_timestamp(raw)
        except (subprocess.CalledProcessError, ValueError, UpdateError):
            continue
    raise UpdateError(f"Could not determine release timestamp for {repo} {tag}")


def git_pin_timestamp(pin: Pin) -> datetime | None:
    if pin.kind != "git_repo" or pin.key != "ref" or not (sha := git_sha(pin.value)):
        return None
    if m := re.match(r"^github:([^/\s]+/[^/\s]+?)(?:\.git)?$", pin.url):
        try:
            return parse_timestamp(run("gh", "api", f"repos/{m[1]}/commits/{sha}", "--jq", ".commit.committer.date // empty", capture=True))
        except (subprocess.CalledProcessError, ValueError, UpdateError) as exc:
            raise UpdateError(f"Could not read commit timestamp for github:{m[1]}@{sha[:12]}") from exc
    for prefix, api_base in (("gitlab:", "https://gitlab.com/api/v4/projects"),
                             ("freedesktop:", "https://gitlab.freedesktop.org/api/v4/projects")):
        if m := re.match(rf"^{re.escape(prefix)}([^/\s]+(?:/[^/\s]+)+?)(?:\.git)?$", pin.url):
            try:
                data = json.loads(run("curl", "-fsSL", f"{api_base}/{quote(m[1], safe='')}/repository/commits/{sha}", capture=True))
                return parse_timestamp(data.get("committed_date", ""))
            except (subprocess.CalledProcessError, ValueError, TypeError, UpdateError) as exc:
                raise UpdateError(f"Could not read commit timestamp for {pin.url}@{sha[:12]}") from exc
    return None


def source_age_days(entry: Entry, old_text: str, new_text: str, tag: str = "", now: datetime | None = None) -> float | None:
    current = now or datetime.now(timezone.utc)
    if entry.release and entry.release.repo and tag:
        return (current - github_release_timestamp(entry.release.repo, tag)).total_seconds() / 86400.0
    for old_pin, new_pin in zip(pins(old_text), pins(new_text)):
        if old_pin != new_pin and new_pin.kind == "git_repo" and new_pin.key == "ref":
            ts = git_pin_timestamp(new_pin)
            return None if ts is None else (current - ts).total_seconds() / 86400.0
    return None


def url_version(old_url: str, new_url: str) -> tuple[str, str]:
    ver = re.compile(r"[0-9]+(?:\.[0-9]+)+")
    for a, b in zip(old_url.split("/"), new_url.split("/")):
        if a != b:
            va, vb = ver.search(a), ver.search(b)
            return (va[0], vb[0]) if va and vb else (a, b)
    return old_url, new_url


def change_summary(old: str, new: str) -> tuple[str, str, str]:
    for a, b in zip(pins(old), pins(new)):
        if a == b:
            continue
        if a.url != b.url and b.kind != "anitya":
            return (*url_version(a.url, b.url), "")
        link = ""
        repo = re.match(r"github:([^/\s]+/[^/\s]+?)(?:\.git)?$", b.url)
        if repo and b.key == "ref" and (dm := DESCRIBE.match(b.value)):
            old_ref, new_ref = git_ref(a.value), git_ref(b.value)
            link = f"[compare](https://github.com/{repo[1]}/compare/{old_ref}...{new_ref})"
            if dm["count"] == "0":
                link = f"[release](https://github.com/{repo[1]}/releases/tag/{new_ref}) · {link}"
        return describe(a.value), describe(b.value), link
    return "", "", ""


def pinned_version(text: str, release: Release) -> str:
    for url in re.findall(r"^\s*url:\s+(\S+)", text, re.MULTILINE):
        if match := re.search(release.pattern, url):
            return match["version"]
    raise UpdateError(f"No source URL matches {release.pattern!r}")


def rewrite_release(text: str, release: Release, tag: str, expect: int | None = None) -> str:
    if not re.fullmatch(release.tag_pattern, tag):
        raise UpdateError(f"Unexpected release tag: {tag!r}")
    count, repl = 0, release.replacement.format(tag=tag, version=tag.removeprefix("v"))

    def replace_value(match):
        nonlocal count
        val = match[2]
        if len({m["version"] for m in re.finditer(release.pattern, val)}) != 1:
            raise UpdateError(f"Expected one release version in url: {val}")
        count += 1
        return match[1] + re.sub(release.pattern, lambda _: repl, val)

    updated = re.sub(r"^(\s*url:\s+'?)([^'\s]+)", replace_value, text, flags=re.MULTILINE)
    expect = release.urls if expect is None else expect
    if count != expect:
        raise UpdateError(f"Expected {expect} source URL(s), found {count}")
    return updated


def latest_release(release: Release) -> str:
    if not release.feed:
        return run("gh", "api", f"repos/{release.repo}/{release.endpoint}", "--jq", release.query, capture=True)
    body = run("curl", "-fsSL", release.feed, capture=True)
    versions = {m["version"] for m in re.finditer(release.feed_pattern, body)
                if re.fullmatch(release.tag_pattern, m["version"])}
    if not versions:
        raise UpdateError(f"No release matching {release.tag_pattern!r} in {release.feed}")
    return max(versions, key=version_key)


def release_links(release: Release, old: str, tag: str) -> str:
    if not release.repo:
        return f"[release]({release.link.format(version=tag.removeprefix('v'))})" if release.link else ""
    old_tag = ("v" if tag.startswith("v") else "") + old.removeprefix("v")
    return (f"[release](https://github.com/{release.repo}/releases/tag/{tag})"
            f" · [compare](https://github.com/{release.repo}/compare/{old_tag}...{tag})")


def update_release(policy: Policy, owner: str, *, check_cooldown: bool = True) -> tuple[str, str, str] | None:
    release = policy.elements[owner].release
    original = (ROOT / "elements" / owner).read_text()
    current, tag = pinned_version(original, release), latest_release(release)
    if not re.fullmatch(release.tag_pattern, tag):
        raise UpdateError(f"Unexpected release tag for {release.repo or release.feed}: {tag!r}")
    if version_key(tag) <= version_key(current):
        return None
    new = tag if current.startswith("v") else tag.removeprefix("v")
    min_age = policy.min_age_days(owner) if check_cooldown else 0
    if min_age > 0 and release.repo:
        age = source_age_days(policy.elements[owner], original, original, tag=tag)
        if age is not None and age < min_age:
            raise DeferredUpdate(current, new, age, min_age)
    if release.generator:
        run(sys.executable, release.generator, tag.removeprefix("v"))
    else:
        moved = [owner, *policy.followers(owner)]
        for name in moved:
            target = ROOT / "elements" / name
            target.write_text(rewrite_release(target.read_text(), release, tag, expect=release.urls if name == owner else 1))
        track(*moved)
    return current, new, release_links(release, current, tag)


def gitlab_file(project: str, sha: str, path: str) -> str:
    return run("curl", "-fsSL", f"{project}/repository/files/{path.replace('/', '%2F')}/raw?ref={sha}", capture=True)


def sync_plugins_community(upstream: str) -> None:
    src = re.search(r"^- kind: tar\n  url: (pypi:[A-Za-z0-9/._-]+\.tar\.gz)\n  ref: ([0-9a-f]{64})$", upstream, re.MULTILINE)
    if not src:
        raise UpdateError("Could not read buildstream-plugins-community pin from GNOME Build Meta")
    path = ROOT / "elements" / PLUGINS_COMMUNITY
    text, count = re.subn(r"^(  url: )pypi:\S+\n(  ref: )\S+$", lambda m: f"{m[1]}{src[1]}\n{m[2]}{src[2]}",
                          path.read_text(), count=1, flags=re.MULTILINE)
    if count != 1:
        raise UpdateError("Missing local buildstream-plugins-community tar source")
    path.write_text(text)


def sync_alsa_utils(upstream: str) -> None:
    lib = re.search(r"^  ref: v([0-9]+(?:\.[0-9]+){2,3})-[0-9]+-g[0-9a-f]{40}$", upstream, re.MULTILINE)
    if not lib:
        raise UpdateError("Could not read the alsa-lib release from freedesktop-sdk")
    body = run("curl", "-fsSL", ALSA_FEED.feed, capture=True)
    candidates = [v for v in {m["version"] for m in re.finditer(ALSA_FEED.feed_pattern, body)}
                  if version_key(v)[:3] == version_key(lib[1])[:3] and version_key(v) <= version_key(lib[1])]
    if not candidates:
        raise UpdateError(f"No alsa-utils release for alsa-lib {lib[1]}")
    path = ROOT / "elements" / ALSA_UTILS
    orig = path.read_text()
    updated = rewrite_release(orig, ALSA_FEED, max(candidates, key=version_key))
    if updated != orig:
        path.write_text(updated)
        track(ALSA_UTILS)


def update_junctions() -> None:
    track(GBM)
    ref = re.search(r"^\s*ref: (\S+)", (ROOT / "elements" / GBM).read_text(), re.MULTILINE)
    sha = DESCRIBE.match(ref[1]) if ref else None
    if not sha:
        raise UpdateError("Could not extract the GNOME Build Meta commit")
    upstream = gitlab_file(GBM_API, sha["sha"], f"elements/{FDSDK}")
    src = re.search(r"^  url: gitlab:freedesktop-sdk/[^\n]+\n(?:(?!^\S)[^\n]*\n)*?^  ref: (\S+)", upstream, re.MULTILINE)
    if not src or not re.fullmatch(r"[A-Za-z0-9._-]+", src[1]):
        raise UpdateError("Could not read the freedesktop-sdk pin from GNOME Build Meta")
    path = ROOT / "elements" / FDSDK
    text, count = re.subn(r"^(\s*)ref:.*$", lambda m: f"{m[1]}ref: {src[1]}", path.read_text(), count=1, flags=re.MULTILINE)
    if count != 1:
        raise UpdateError("Missing local freedesktop-sdk ref")
    path.write_text(text)
    fdsdk_sha = DESCRIBE.match(src[1])
    if not fdsdk_sha:
        raise UpdateError(f"Cannot read a commit from the freedesktop-sdk ref {src[1]!r}")
    sync_plugins_community(gitlab_file(GBM_API, sha["sha"], f"elements/{PLUGINS_COMMUNITY}"))
    sync_alsa_utils(gitlab_file(FDSDK_API, fdsdk_sha["sha"], "elements/components/alsa-lib.bst"))


@dataclass
class Update:
    element: str
    files: list[str]
    old: str = ""
    new: str = ""
    links: str = ""
    note: str = ""
    major: bool = False


@dataclass
class Report:
    group: str
    updates: list[Update] = field(default_factory=list)
    deferred: list[dict] = field(default_factory=list)
    failures: list[dict] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2) + "\n"


def is_major(old: str, new: str) -> bool:
    a, b = (re.search(r"(?<![0-9a-f])[0-9]+(?=\.)", v) for v in (old, new))
    return bool(a and b and a[0] != b[0])


def finish(policy: Policy, owner: str, saved: dict, released: tuple | None, *, check_cooldown: bool = True) -> Update | None:
    changes = {}
    for path, before in saved.items():
        after = (ROOT / path).read_bytes()
        if before != after:
            changes[path] = before.decode(), after.decode()
            check_pins(path.removeprefix("elements/"), *changes[path])
    if not any(substantive(*pair) for pair in changes.values()):
        if changes:
            restore(saved)
        return None
    rel = f"elements/{owner}"
    min_age = policy.min_age_days(owner) if check_cooldown else 0
    if not released and min_age and rel in changes:
        age = source_age_days(policy.elements[owner], *changes[rel])
        if age is not None and age < min_age:
            old, new, _ = change_summary(*changes[rel])
            raise DeferredUpdate(old, new, age, min_age)
    for path in changes:
        check_patches(path.removeprefix("elements/"))
    if released:
        old, new, link = released
    else:
        old = new = link = ""
        for path, pair in changes.items():
            old, new, link = change_summary(*pair)
            if old or new:
                if path != rel:
                    old = f"{Path(path).stem} {old}"
                break
    return Update(owner, list(changes), old, new, link, policy.elements[owner].note, is_major(old, new))


def attempt(policy: Policy, owner: str, saved: dict, report: Report, move: bool, *, check_cooldown: bool = True) -> None:
    entry = policy.elements[owner]
    print(f"{'Updating' if move else 'Checking'} {owner}", flush=True)
    try:
        with restored_on_failure(saved):
            released = None
            if move and entry.hook == "junctions":
                update_junctions()
            elif move and entry.release:
                released = update_release(policy, owner, check_cooldown=check_cooldown)
            elif move:
                track(owner)
            update = finish(policy, owner, saved, released, check_cooldown=check_cooldown)
    except DeferredUpdate as exc:
        print(f"Deferred {owner}: {exc}", flush=True)
        report.deferred.append({"element": owner, "old": exc.old, "new": exc.new,
                                "age_days": round(exc.age_days, 1), "min_age_days": exc.min_age_days})
        return
    except (OSError, ValueError, UpdateError, subprocess.CalledProcessError) as exc:
        reason = (f"`{' '.join(map(str, exc.cmd[:6]))}` exited {exc.returncode}; see the run log"
                  if isinstance(exc, subprocess.CalledProcessError) else str(exc))
        print(f"FAILED {owner}: {reason}", file=sys.stderr, flush=True)
        report.failures.append({"element": owner, "error": reason[:500]})
        return
    if update:
        print(f"Updated {owner}: {update.old} -> {update.new}", flush=True)
        report.updates.append(update)


def update_group(policy: Policy, group: str, owners: list[str], *, check_cooldown: bool = True) -> Report:
    report = Report(group)
    plain = [o for o in owners if not policy.elements[o].release and not policy.elements[o].hook]
    before = {o: snapshot(policy.files(o)) for o in owners}
    retry: set[str] = set()
    try:
        track(*plain)
    except subprocess.CalledProcessError as exc:
        retry = getattr(exc, "failed", set()) or set(plain)
    for owner in owners:
        move = owner not in plain or (owner in retry and before[owner] == snapshot(policy.files(owner)))
        attempt(policy, owner, before[owner], report, move=move, check_cooldown=check_cooldown)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    select = parser.add_mutually_exclusive_group()
    select.add_argument("--group")
    select.add_argument("--element")
    parser.add_argument("--skip", default="")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--no-cooldown", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    policy = load_policy()

    if args.list:
        for name in policy.groups:
            for owner in policy.owners(name):
                if not args.group or args.group == name:
                    print(f"{name}\t{owner}")
        return 0

    skip = set(args.skip.split())
    if args.element:
        entry = policy.elements.get(args.element)
        if not entry or not entry.group:
            parser.error(f"{args.element} is not an updated owner in updates.toml")
        groups = {entry.group: [args.element]}
    else:
        names = [args.group] if args.group else list(policy.groups)
        for name in names:
            if name not in policy.groups:
                parser.error(f"unknown group {name!r}")
        groups = {name: [o for o in policy.owners(name) if o not in skip] for name in names}
        skipped_by_group = {name: [o for o in policy.owners(name) if o in skip] for name in names}
    if args.element:
        skipped_by_group = {}

    failed = False
    for name, owners in groups.items():
        report = update_group(policy, name, owners, check_cooldown=not args.no_cooldown)
        report.skipped = skipped_by_group.get(name, [])
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(report.to_json())
        failed |= bool(report.failures)
        print(f"{name}: {len(report.updates)} updated, {len(report.deferred)} deferred, {len(report.failures)} failed", flush=True)
    if failed:
        print("Failed updates were restored to their starting contents.", file=sys.stderr)
        return 1
    print("Review git diff, then run mise run validate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
