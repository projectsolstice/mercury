#!/usr/bin/env python3
"""Move source pins to their newest upstream versions, as updates.toml says.

Edits element files in the working tree only: no commits, pushes or pull
requests (scripts/update_pr.py does that in CI). Every update is checked
before it is kept; a failed update restores the files it touched and the
other updates go on.

    just update-sources --list                 # owners per group, no network
    just update-sources --group routine        # one group
    just update-sources --element system/kuiper.bst # one owner (and its followers)
"""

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


class UpdateError(Exception):
    """An update that must not be kept; its files are restored."""


class DeferredUpdate(Exception):
    """An update held back until it satisfies the group's release cooldown."""

    def __init__(self, old: str, new: str, age_days: float, min_age_days: int) -> None:
        self.old = old
        self.new = new
        self.age_days = age_days
        self.min_age_days = min_age_days
        summary = f"{old} -> {new}" if old and new else "update"
        super().__init__(f"{summary} is {age_days:.1f}d old (needs {min_age_days}d)")


# ── policy ───────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Release:
    # GitHub repository for the release lookup and changelog links; empty for
    # a feed outside GitHub.
    repo: str = ""
    # Matches the version inside a source URL (group "version"); every match in
    # one URL must carry the same version and is replaced by `replacement`
    # (fields: tag, version).
    pattern: str = ""
    replacement: str = ""
    query: str = ".tag_name"
    endpoint: str = "releases/latest"
    tag_pattern: str = r"v[0-9]+\.[0-9]+\.[0-9]+"
    # Pins the release (and its followers) in place of a URL rewrite; called
    # with the version (tag without "v").
    generator: str = ""
    # Releases outside GitHub: fetch this URL and take the newest version
    # matching feed_pattern (group "version").
    feed: str = ""
    feed_pattern: str = ""
    urls: int = 1
    # Changelog link ({version}) for a feed outside GitHub.
    link: str = ""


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
        """Repository paths an update of `owner` may rewrite."""
        return [f"elements/{e}" for e in (owner, *self.followers(owner))]

    def min_age_days(self, owner: str) -> int:
        entry = self.elements[owner]
        if entry.min_age_days is not None:
            return entry.min_age_days
        return self.groups[entry.group].min_age_days


def load_policy(path: Path | None = None) -> Policy:
    data = tomllib.loads((path or ROOT / "updates.toml").read_text())
    groups = {name: Group(automerge=bool(g.get("automerge", False)),
                          title=g.get("title", name),
                          min_age_days=int(g.get("min_age_days", 0)))
              for name, g in data.pop("groups").items()}
    elements = {}
    for element, raw in data.items():
        release = raw.pop("release", None)
        elements[element] = Entry(release=Release(**release) if release is not None else None, **raw)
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
        if entry.min_age_days is not None:
            if not entry.group:
                raise ValueError(f"{element}: min_age_days needs a group")
            if entry.min_age_days < 0:
                raise ValueError(f"{element}: min_age_days must be non-negative")
        if entry.follows:
            owner = policy.elements.get(entry.follows)
            if owner is None or not owner.group:
                raise ValueError(f"{element}: follows {entry.follows!r}, which is not updated")
            if not (owner.release or owner.hook):
                raise ValueError(f"{element}: {entry.follows} is plain-tracked and cannot move followers")
        if (entry.release or entry.hook) and not entry.group:
            raise ValueError(f"{element}: release and hook need a group")
        if entry.release and entry.hook:
            raise ValueError(f"{element}: release and hook are exclusive")
        if entry.hook and entry.hook not in HOOKS:
            raise ValueError(f"{element}: unknown hook {entry.hook!r}")
        if entry.release and not entry.release.generator and not (
                entry.release.pattern and entry.release.replacement):
            raise ValueError(f"{element}: a release needs pattern and replacement, or a generator")


# ── commands ─────────────────────────────────────────────────────────────────

def run(*args: str, capture: bool = False) -> str:
    result = subprocess.run(args, cwd=ROOT, check=True, text=True, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else ""


class TrackError(subprocess.CalledProcessError):
    """`bst source track` failed; `failed` names the elements it reported."""
    failed: set[str] = set()


TRACK_FAILURE = re.compile(r"\[\s*track:(?P<element>\S+\.bst)\s*\]\s+FAILURE")


def bst(*args: str) -> None:
    run("just", "bst", "--no-interactive", "-o", "arch", "x86_64", *args)


def track(*elements: str) -> None:
    """Track elements in one BuildStream session. Each element's new ref is
    saved as its own job finishes, so with `--on-error continue` one failure
    leaves the others tracked; the call then raises TrackError naming the
    elements BuildStream reported as failed."""
    if not elements:
        return
    args = ["just", "bst", "--no-interactive", "-o", "arch", "x86_64",
            "--on-error", "continue", "source", "track", *elements]
    failed = set()
    with subprocess.Popen(args, cwd=ROOT, text=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        for line in proc.stdout:
            print(line, end="", flush=True)
            if m := TRACK_FAILURE.search(re.sub(r"\x1b\[[0-9;]*m", "", line)):
                failed.add(m["element"])
    if proc.returncode:
        error = TrackError(proc.returncode, args)
        error.failed = failed & set(elements)
        raise error


def check_patches(element: str) -> None:
    """Stage a patched element's sources: tracking does not apply patch
    sources, so a local patch that stopped applying only shows here."""
    if not PATCHED.search((ROOT / "elements" / element).read_text()):
        return
    print(f"Checking local patches still apply: {element}", flush=True)
    parent = ROOT / ".source-check"
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as scratch:
        dest = Path(scratch).relative_to(ROOT) / "source"
        bst("source", "checkout", "--deps", "none", "--directory", str(dest), element)


# ── snapshots ────────────────────────────────────────────────────────────────

def snapshot(paths: list[str]) -> dict[str, bytes]:
    """Only existing element files belong to an update, owner first."""
    return {path: (ROOT / path).read_bytes() for path in paths}


def restore(saved: dict[str, bytes]) -> None:
    for rel, content in saved.items():
        path = ROOT / rel
        if not path.exists() or path.read_bytes() != content:
            path.write_bytes(content)


@contextmanager
def restored_on_failure(saved: dict[str, bytes]):
    try:
        yield
    except BaseException:
        restore(saved)
        raise


# ── pin checks ───────────────────────────────────────────────────────────────

# Source kinds whose pins move with the element that owns them (cargo crates
# re-pinned from Cargo.lock) or that hold no network pin.
NESTED_KINDS = {"cargo2", "registry", "go_module", "gen_cargo_lock", "local", "patch",
                "patch_queue"}


# Kinds whose URL names one immutable file: new content under the same URL
# (and anitya version) is a re-roll or tampering, never an update. A docker
# URL with `track:` names a moving tag, so its digest legitimately changes.
IMMUTABLE_KINDS = {"tar", "remote", "zip", "anitya"}


@dataclass(frozen=True)
class Pin:
    kind: str
    url: str
    key: str      # ref, sha256sum or version
    value: str
    version: str  # an anitya source's version, which its checksum belongs to


def pins(text: str) -> list[Pin]:
    """Every network pin of an element, in file order. Arch conditionals give
    one source several url/ref pairs; each pair is its own pin."""
    out = []
    kind = url = version = ""
    for line in text.splitlines():
        if m := re.match(r"^\s*-\s+kind:\s*(\S+)", line):
            kind, url, version = m[1], "", ""
            continue
        if kind in NESTED_KINDS:
            continue
        if m := re.match(r"^\s*-?\s*url:\s+['\"]?([^'\"\s]+)", line):
            url = m[1]
        elif url and (m := re.match(r"^\s*(ref|sha256sum|version):\s+['\"]?([^'\"\s]+)['\"]?\s*(#.*)?$",
                                    line)):
            if m[1] == "version":
                version = m[2]
            out.append(Pin(kind, url, m[1], m[2], version))
    return out


def check_pins(element: str, old: str, new: str) -> None:
    """Refuse changes that look like upstream rewriting history rather than
    releasing: a URL (or anitya version) whose content changed, a tag that now
    names another commit, or an older tag picked for the same commit."""
    old_pins, new_pins = pins(old), pins(new)
    sums = {(p.url, p.version): p.value for p in old_pins
            if p.kind in IMMUTABLE_KINDS and SHA256.fullmatch(p.value)}
    for p in new_pins:
        before = sums.get((p.url, p.version))
        if p.kind in IMMUTABLE_KINDS and SHA256.fullmatch(p.value) and before and before != p.value:
            what = f"{p.url} {p.version}".strip()
            raise UpdateError(f"{element}: {what} now serves different content (checksum "
                              f"changed, URL and version did not); verify the re-roll by hand")
    described = [m for p in old_pins if p.key == "ref" and (m := DESCRIBE.match(p.value))]
    old_refs = {m["sha"]: m["tag"] for m in described}
    old_tags = {m["tag"]: m["sha"] for m in described if m["count"] == "0"}
    for p in new_pins:
        m = DESCRIBE.match(p.value) if p.key == "ref" else None
        if not m:
            continue
        if m["count"] == "0" and old_tags.get(m["tag"], m["sha"]) != m["sha"]:
            raise UpdateError(f"{element}: tag {m['tag']} moved from {old_tags[m['tag']][:12]} "
                              f"to {m['sha'][:12]}; verify the re-tag by hand")
        before = old_refs.get(m["sha"])
        if before and before != m["tag"] and version_key(m["tag"]) < version_key(before):
            raise UpdateError(f"{element}: commit {m['sha'][:12]} went from {before} to the older "
                              f"tag {m['tag']}; hand-edit the ref")


def substantive(old: str, new: str) -> bool:
    """False when tracking only reformatted refs: the same commits, checksums,
    versions and URLs are pinned."""
    def ids(text: str) -> list[str]:
        return sorted(SHA40.findall(text) + SHA256.findall(text)
                      + re.findall(r"^\s*version:\s+['\"]?([^'\"\s]+)", text, re.MULTILINE)
                      + re.findall(r"^\s*-?\s*url:\s+['\"]?([^'\"\s]+)", text, re.MULTILINE))
    return ids(old) != ids(new)


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"[0-9]+", version))


def describe(value: str) -> str:
    """Readable version for a pinned value."""
    if m := DESCRIBE.match(value):
        return m["tag"] if m["count"] == "0" else f"{m['tag']}+{m['count']} ({m['sha'][:12]})"
    if SHA40.fullmatch(value):
        return value[:12]
    if SHA256.fullmatch(value):
        return f"sha256:{value[:12]}"
    return value


def git_ref(value: str) -> str:
    """What GitHub can compare: the tag of an exact tag, else the commit."""
    if m := DESCRIBE.match(value):
        return m["tag"] if m["count"] == "0" else m["sha"]
    return value


def git_sha(value: str) -> str:
    """40-char commit SHA from a describe or plain git_repo ref."""
    if m := DESCRIBE.match(value):
        return m["sha"]
    if SHA40.fullmatch(value):
        return value
    return ""


def parse_timestamp(raw: str) -> datetime:
    """Parse an ISO-8601 timestamp into timezone-aware UTC."""
    value = raw.strip()
    if not value:
        raise UpdateError("Empty timestamp from upstream API")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def github_release_timestamp(repo: str, tag: str) -> datetime:
    """Published timestamp of a GitHub release, falling back to its tag commit."""
    for endpoint, jq in (
        (f"repos/{repo}/releases/tags/{tag}", ".published_at // .created_at // empty"),
        (f"repos/{repo}/commits/{tag}", ".commit.committer.date // empty"),
    ):
        try:
            raw = run("gh", "api", endpoint, "--jq", jq, capture=True)
            if raw:
                return parse_timestamp(raw)
        except (subprocess.CalledProcessError, ValueError, UpdateError):
            continue
    raise UpdateError(f"Could not determine release timestamp for {repo} {tag}")


def git_pin_timestamp(pin: Pin) -> datetime | None:
    """Commit timestamp of a tracked git_repo pin on supported forges."""
    if pin.kind != "git_repo" or pin.key != "ref":
        return None
    sha = git_sha(pin.value)
    if not sha:
        return None
    if m := re.match(r"^github:([^/\s]+/[^/\s]+?)(?:\.git)?$", pin.url):
        try:
            raw = run("gh", "api", f"repos/{m[1]}/commits/{sha}",
                      "--jq", ".commit.committer.date // empty", capture=True)
            return parse_timestamp(raw)
        except (subprocess.CalledProcessError, ValueError, UpdateError) as exc:
            raise UpdateError(
                f"Could not read commit timestamp for github:{m[1]}@{sha[:12]}") from exc
    for prefix, api_base in (
        ("gitlab:", "https://gitlab.com/api/v4/projects"),
        ("freedesktop:", "https://gitlab.freedesktop.org/api/v4/projects"),
    ):
        if m := re.match(rf"^{re.escape(prefix)}([^/\s]+(?:/[^/\s]+)+?)(?:\.git)?$", pin.url):
            project = quote(m[1], safe="")
            try:
                data = json.loads(
                    run("curl", "-fsSL", f"{api_base}/{project}/repository/commits/{sha}",
                        capture=True))
                return parse_timestamp(data.get("committed_date", ""))
            except (subprocess.CalledProcessError, ValueError, TypeError, UpdateError) as exc:
                raise UpdateError(
                    f"Could not read commit timestamp for {pin.url}@{sha[:12]}") from exc
    return None


def source_age_days(entry: Entry, old_text: str, new_text: str, tag: str = "",
                    now: datetime | None = None) -> float | None:
    """Age in days of the updated upstream release/commit, or None if forge has no API."""
    current = now or datetime.now(timezone.utc)
    if entry.release and entry.release.repo and tag:
        ts = github_release_timestamp(entry.release.repo, tag)
        return (current - ts).total_seconds() / 86400.0
    for old_pin, new_pin in zip(pins(old_text), pins(new_text)):
        if old_pin == new_pin:
            continue
        if new_pin.kind == "git_repo" and new_pin.key == "ref":
            ts = git_pin_timestamp(new_pin)
            return None if ts is None else (current - ts).total_seconds() / 86400.0
    return None


def url_version(old_url: str, new_url: str) -> tuple[str, str]:
    """The version in the first differing path component of two URLs."""
    version = re.compile(r"[0-9]+(?:\.[0-9]+)+")
    for a, b in zip(old_url.split("/"), new_url.split("/")):
        if a != b:
            va, vb = version.search(a), version.search(b)
            return (va[0], vb[0]) if va and vb else (a, b)
    return old_url, new_url


def change_summary(old: str, new: str) -> tuple[str, str, str]:
    """(old, new, links) for the first pin that changed, for the PR table."""
    for a, b in zip(pins(old), pins(new)):
        if a == b:
            continue
        if a.url != b.url and b.kind != "anitya":
            old_v, new_v = url_version(a.url, b.url)
            return old_v, new_v, ""
        link = ""
        repo = re.match(r"github:([^/\s]+/[^/\s]+?)(?:\.git)?$", b.url)
        if repo and b.key == "ref" and DESCRIBE.match(b.value):
            old_ref, new_ref = git_ref(a.value), git_ref(b.value)
            link = f"[compare](https://github.com/{repo[1]}/compare/{old_ref}...{new_ref})"
            if DESCRIBE.match(b.value)["count"] == "0":
                link = f"[release](https://github.com/{repo[1]}/releases/tag/{new_ref}) · {link}"
        return describe(a.value), describe(b.value), link
    return "", "", ""


# ── releases ─────────────────────────────────────────────────────────────────

def pinned_version(text: str, release: Release) -> str:
    for url in re.findall(r"^\s*url:\s+(\S+)", text, re.MULTILINE):
        if match := re.search(release.pattern, url):
            return match["version"]
    raise UpdateError(f"No source URL matches {release.pattern!r}")


def rewrite_release(text: str, release: Release, tag: str,
                    expect: int | None = None) -> str:
    if not re.fullmatch(release.tag_pattern, tag):
        raise UpdateError(f"Unexpected release tag: {tag!r}")
    count = 0
    replacement = release.replacement.format(tag=tag, version=tag.removeprefix("v"))

    def replace_value(match):
        nonlocal count
        value = match[2]
        if len({m["version"] for m in re.finditer(release.pattern, value)}) != 1:
            raise UpdateError(f"Expected one release version in url: {value}")
        count += 1
        return match[1] + re.sub(release.pattern, lambda _: replacement, value)

    updated = re.sub(r"^(\s*url:\s+'?)([^'\s]+)", replace_value, text, flags=re.MULTILINE)
    expect = release.urls if expect is None else expect
    if count != expect:
        raise UpdateError(f"Expected {expect} source URL(s), found {count}")
    return updated


def latest_release(release: Release) -> str:
    if not release.feed:
        return run("gh", "api", f"repos/{release.repo}/{release.endpoint}",
                   "--jq", release.query, capture=True)
    body = run("curl", "-fsSL", release.feed, capture=True)
    versions = {m["version"] for m in re.finditer(release.feed_pattern, body)
                if re.fullmatch(release.tag_pattern, m["version"])}
    if not versions:
        raise UpdateError(f"No release matching {release.tag_pattern!r} in {release.feed}")
    return max(versions, key=version_key)


def release_links(release: Release, old: str, tag: str) -> str:
    if not release.repo:
        return f"[release]({release.link.format(version=tag.removeprefix('v'))})" if release.link else ""
    out = f"[release](https://github.com/{release.repo}/releases/tag/{tag})"
    old_tag = ("v" if tag.startswith("v") else "") + old.removeprefix("v")
    return out + f" · [compare](https://github.com/{release.repo}/compare/{old_tag}...{tag})"


def update_release(policy: Policy, owner: str, *,
                   check_cooldown: bool = True) -> tuple[str, str, str] | None:
    """Advance a release URL; return (old, new, links) or None when current."""
    release = policy.elements[owner].release
    path = ROOT / "elements" / owner
    original = path.read_text()
    current = pinned_version(original, release)
    tag = latest_release(release)
    if not re.fullmatch(release.tag_pattern, tag):
        raise UpdateError(f"Unexpected release tag for {release.repo or release.feed}: {tag!r}")
    if version_key(tag) <= version_key(current):
        # A feed can list an older build than the pin; never move backwards.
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
            expected = release.urls if name == owner else 1
            target.write_text(rewrite_release(target.read_text(), release, tag, expect=expected))
        track(*moved)
    return current, new, release_links(release, current, tag)


# ── junctions ────────────────────────────────────────────────────────────────

def gitlab_file(project: str, sha: str, path: str) -> str:
    quoted = path.replace("/", "%2F")
    url = f"{project}/repository/files/{quoted}/raw?ref={sha}"
    return run("curl", "-fsSL", url, capture=True)


GBM_API = "https://gitlab.gnome.org/api/v4/projects/GNOME%2Fgnome-build-meta"
FDSDK_API = "https://gitlab.com/api/v4/projects/freedesktop-sdk%2Ffreedesktop-sdk"
ALSA_FEED = Release(
    pattern=r"alsa-utils-(?P<version>[0-9.]+)\.tar", replacement="alsa-utils-{version}.tar",
    tag_pattern=r"[0-9]+(?:\.[0-9]+){2,3}", feed="https://www.alsa-project.org/files/pub/utils/",
    feed_pattern=r"alsa-utils-(?P<version>[0-9]+(?:\.[0-9]+){2,3})\.tar\.bz2")


def sync_plugins_community(upstream: str) -> None:
    source = re.search(r"^- kind: tar\n  url: (pypi:[A-Za-z0-9/._-]+\.tar\.gz)\n"
                       r"  ref: ([0-9a-f]{64})$", upstream, re.MULTILINE)
    if not source:
        raise UpdateError("Could not read buildstream-plugins-community pin from GNOME Build Meta")
    path = ROOT / "elements" / PLUGINS_COMMUNITY
    text, count = re.subn(r"^(  url: )pypi:\S+\n(  ref: )\S+$",
                          lambda m: f"{m[1]}{source[1]}\n{m[2]}{source[2]}",
                          path.read_text(), count=1, flags=re.MULTILINE)
    if count != 1:
        raise UpdateError("Missing local buildstream-plugins-community tar source")
    path.write_text(text)


def sync_alsa_utils(upstream: str) -> None:
    """Build the alsa-utils release matching freedesktop-sdk's alsa-lib."""
    lib = re.search(r"^  ref: v([0-9]+(?:\.[0-9]+){2,3})-[0-9]+-g[0-9a-f]{40}$", upstream, re.MULTILINE)
    if not lib:
        raise UpdateError("Could not read the alsa-lib release from freedesktop-sdk")
    body = run("curl", "-fsSL", ALSA_FEED.feed, capture=True)
    # alsa-lib hotfixes (1.2.16.1) pair with the alsa-utils release of their series.
    candidates = [v for v in {m["version"] for m in re.finditer(ALSA_FEED.feed_pattern, body)}
                  if version_key(v)[:3] == version_key(lib[1])[:3]
                  and version_key(v) <= version_key(lib[1])]
    if not candidates:
        raise UpdateError(f"No alsa-utils release for alsa-lib {lib[1]}")
    path = ROOT / "elements" / ALSA_UTILS
    original = path.read_text()
    updated = rewrite_release(original, ALSA_FEED, max(candidates, key=version_key))
    if updated != original:
        path.write_text(updated)
        track(ALSA_UTILS)


def update_junctions() -> None:
    """Track gnome-build-meta, then derive the SDK, plugin and alsa-utils pins
    from the commit it lands on. Never track the SDK independently."""
    track(GBM)
    gbm = (ROOT / "elements" / GBM).read_text()
    ref = re.search(r"^\s*ref: (\S+)", gbm, re.MULTILINE)
    sha = DESCRIBE.match(ref[1]) if ref else None
    if not sha:
        raise UpdateError("Could not extract the GNOME Build Meta commit")
    upstream = gitlab_file(GBM_API, sha["sha"], f"elements/{FDSDK}")
    # Read the ref from the git source, not another source or config block.
    source = re.search(r"^  url: gitlab:freedesktop-sdk/[^\n]+\n"
                       r"(?:(?!^\S)[^\n]*\n)*?^  ref: (\S+)", upstream, re.MULTILINE)
    if not source or not re.fullmatch(r"[A-Za-z0-9._-]+", source[1]):
        raise UpdateError("Could not read the freedesktop-sdk pin from GNOME Build Meta")
    path = ROOT / "elements" / FDSDK
    text, count = re.subn(r"^(\s*)ref:.*$", lambda m: f"{m[1]}ref: {source[1]}",
                          path.read_text(), count=1, flags=re.MULTILINE)
    if count != 1:
        raise UpdateError("Missing local freedesktop-sdk ref")
    path.write_text(text)
    fdsdk_sha = DESCRIBE.match(source[1])
    if not fdsdk_sha:
        raise UpdateError(f"Cannot read a commit from the freedesktop-sdk ref {source[1]!r}")
    sync_plugins_community(gitlab_file(GBM_API, sha["sha"], f"elements/{PLUGINS_COMMUNITY}"))
    sync_alsa_utils(gitlab_file(FDSDK_API, fdsdk_sha["sha"], "elements/components/alsa-lib.bst"))


# ── updates ──────────────────────────────────────────────────────────────────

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

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2) + "\n"


def finish(policy: Policy, owner: str, saved: dict, released: tuple | None,
           *, check_cooldown: bool = True) -> Update | None:
    """Check an owner's updated files and describe the update. Returns None
    (with the files restored) when nothing real changed; raises UpdateError
    to reject the update."""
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
        # The owner comes first. A junction follower can change on its own.
        for path, pair in changes.items():
            old, new, link = change_summary(*pair)
            if old or new:
                if path != rel:
                    old = f"{Path(path).stem} {old}"
                break
    return Update(owner, list(changes), old, new, link, policy.elements[owner].note, is_major(old, new))


def is_major(old: str, new: str) -> bool:
    """True when the leading version number changed (1.5.1 -> 3.3.2). Raw
    commits and pre-1.0 minors are not treated as majors."""
    a, b = (re.search(r"(?<![0-9a-f])[0-9]+(?=\.)", v) for v in (old, new))
    return bool(a and b and a[0] != b[0])


def attempt(policy: Policy, owner: str, saved: dict, report: Report, move: bool,
            *, check_cooldown: bool = True) -> None:
    """Update one owner from `saved` (its files before any tracking). With
    `move`, run its updater first; otherwise a batch track already moved it."""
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
                                "age_days": round(exc.age_days, 1),
                                "min_age_days": exc.min_age_days})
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


def update_group(policy: Policy, group: str, owners: list[str],
                 *, check_cooldown: bool = True) -> Report:
    """Update `owners` of one group. Plain-tracked owners share one BuildStream
    session; each is then checked on its own. After a failed batch, the owners
    BuildStream reported (or, if it named none, every owner the batch left
    unchanged) are retried alone, so a failure is attributed to its element."""
    report = Report(group)
    plain = [o for o in owners if not policy.elements[o].release and not policy.elements[o].hook]
    before = {o: snapshot(policy.files(o)) for o in owners}
    retry: set[str] = set()
    try:
        track(*plain)
    except subprocess.CalledProcessError as exc:
        # Retry the elements BuildStream named; if it named none, every
        # owner the batch left unchanged is a suspect.
        retry = getattr(exc, "failed", set()) or set(plain)
    for owner in owners:
        move = owner not in plain
        if not move and owner in retry:
            move = before[owner] == snapshot(policy.files(owner))
        attempt(policy, owner, before[owner], report, move=move, check_cooldown=check_cooldown)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    select = parser.add_mutually_exclusive_group()
    select.add_argument("--group", help="update one group from updates.toml")
    select.add_argument("--element", help="update one owner and its followers")
    parser.add_argument("--skip", default="", help="space-separated owners to hold back")
    parser.add_argument("--list", action="store_true", help="print owners per group and exit")
    parser.add_argument("--no-cooldown", action="store_true",
                        help="bypass release cooldown checks")
    parser.add_argument("--report", type=Path, help="write the update report (JSON) here")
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

    failed = False
    for name, owners in groups.items():
        report = update_group(policy, name, owners, check_cooldown=not args.no_cooldown)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(report.to_json())
        failed |= bool(report.failures)
        print(f"{name}: {len(report.updates)} updated, {len(report.deferred)} deferred, "
              f"{len(report.failures)} failed", flush=True)
    if failed:
        print("Failed updates were restored to their starting contents.", file=sys.stderr)
        return 1
    print("Review git diff, then run just validate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
