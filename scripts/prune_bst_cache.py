#!/usr/bin/env python3
"""Prune the ghcr artifact cache down to what the image closure still needs."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys
import urllib.request

API = "https://api.github.com"
URI_PREFIX = "urn:fdc:buildstream.build:2020:artifact:"
PROJECTS = {
    "freedesktop-sdk.bst": "freedesktop-sdk",
    "gnome-build-meta.bst": "gnome",
    "freedesktop-sdk-extra.bst": "freedesktop-sdk-extra",
}
LOCAL_PROJECT = "mercury"
MIN_LIVE = 200
MAX_DELETE_FRACTION = 0.5


def artifact_uri(element: str, key: str) -> str:
    *junctions, path = element.split(":")
    project = PROJECTS[junctions[-1]] if junctions else LOCAL_PROJECT
    normal = path.removesuffix(".bst").replace("/", "-")
    return f"{URI_PREFIX}{project}/{normal}/{key}"


def tag_for(uri: str) -> str:
    return hashlib.sha256(uri.encode()).hexdigest()


def live_tags(lines: list[str]) -> set[str]:
    tags = set()
    for line in lines:
        if "||" not in line:
            continue
        element, key = (part.strip() for part in line.split("||", 1))
        if not key or set(key) == {"-"}:
            raise ValueError(f"{element} has no cache key; run bst show after loading every junction")
        tags.add(tag_for(artifact_uri(element, key)))
    return tags


def stale_versions(versions: list[dict], live: set[str], now: datetime.datetime, min_age_days: int) -> list[dict]:
    cutoff = now - datetime.timedelta(days=min_age_days)
    return [
        v for v in versions
        if datetime.datetime.fromisoformat(v["updated_at"].replace("Z", "+00:00")) < cutoff
        and not (set(v.get("metadata", {}).get("container", {}).get("tags", [])) & live)
    ]


def api(method: str, path: str, token: str) -> tuple[object, dict]:
    req = urllib.request.Request(API + path, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read()
        return (json.loads(body) if body else None), dict(resp.headers)


def list_versions(owner: str, package: str, token: str) -> list[dict]:
    versions, page = [], 1
    while batch := api("GET", f"/orgs/{owner}/packages/container/{package}/versions?per_page=100&page={page}", token)[0]:
        versions.extend(batch)
        page += 1
    return versions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keys", action="append", required=True)
    parser.add_argument("--owner", default="projectsolstice")
    parser.add_argument("--package", default="mercury-bst-cache")
    parser.add_argument("--min-age-days", type=int, default=30)
    parser.add_argument("--delete", action="store_true")
    args = parser.parse_args(argv)

    lines = [line for p in args.keys for line in open(p).read().splitlines()]
    live = live_tags(lines)
    if len(live) < MIN_LIVE:
        print(f"refusing: only {len(live)} live artifacts", file=sys.stderr)
        return 1

    token = os.environ["GITHUB_TOKEN"]
    versions = list_versions(args.owner, args.package, token)
    stale = stale_versions(versions, live, datetime.datetime.now(datetime.timezone.utc), args.min_age_days)
    print(f"{len(live)} live, {len(versions)} total, {len(stale)} stale (>{args.min_age_days}d)")
    if versions and len(stale) / len(versions) > MAX_DELETE_FRACTION:
        print(f"refusing: would delete >{MAX_DELETE_FRACTION:.0%} of cache", file=sys.stderr)
        return 1
    for v in stale:
        tags = ",".join(v.get("metadata", {}).get("container", {}).get("tags", [])) or "untagged"
        print(f"{'delete' if args.delete else 'would delete'} {v['id']} {tags} {v['updated_at']}")
        if args.delete:
            api("DELETE", f"/orgs/{args.owner}/packages/container/{args.package}/versions/{v['id']}", token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
