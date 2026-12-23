#!/usr/bin/env python3
"""Publish one group's update report as a pull request."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from scripts import update_sources as sources

REMOTE = "origin"
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
LABELS = {
    "dependencies": ("0366d6", "Dependency updates"),
    "build": ("5319e7", "Run the full image build and install test"),
}


def run(*args: str, check: bool = True, input: str | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_AUTHOR_NAME": BOT_NAME, "GIT_AUTHOR_EMAIL": BOT_EMAIL,
           "GIT_COMMITTER_NAME": BOT_NAME, "GIT_COMMITTER_EMAIL": BOT_EMAIL}
    stdin = {"input": input} if input is not None else {"stdin": subprocess.DEVNULL}
    return subprocess.run(args, cwd=sources.ROOT, text=True, capture_output=True, check=check, env=env, **stdin)


def git(*args: str, check: bool = True) -> str:
    return run("git", *args, check=check).stdout.strip()


def gh(*args: str, input: str | None = None) -> str:
    return run("gh", *args, input=input).stdout.strip()


def commit_title(update: dict) -> str:
    name = Path(update["element"]).stem
    change = f" {update['old']} -> {update['new']}" if update["old"] and update["new"] else ""
    return f"chore(deps): update {name}{change}"


def title(report: dict, group_title: str) -> str:
    updates = report["updates"]
    return commit_title(updates[0]) if len(updates) == 1 else f"chore(deps): update {len(updates)} {group_title} sources"


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def body(report: dict, group: str, automerge: bool, run_url: str, majors: list[str] = ()) -> str:
    lines = [f"Automated source update for **{group}**" + (f" ([run]({run_url}))." if run_url else "."), ""]
    if report["updates"]:
        lines += ["| Element | Change | Links | Note |", "|---|---|---|---|"]
        for u in report["updates"]:
            change = f"`{u['old']}` → `{u['new']}`" if u["old"] and u["new"] else "re-pinned"
            if u.get("major"):
                change += " **major**"
            lines.append(f"| `{u['element']}` | {cell(change)} | {u['links']} | {cell(u['note'])} |")
        lines.append("")
    if report.get("deferred"):
        lines += ["**Waiting for release cooldown**:", ""]
        for d in report["deferred"]:
            change = f"`{d['old']}` → `{d['new']}`" if d.get("old") and d.get("new") else "update"
            lines.append(f"- `{d['element']}` ({cell(change)}): {d['age_days']:.1f}d old, needs {d['min_age_days']}d")
        lines.append("")
    if report["failures"]:
        lines += ["**Not updated**:", ""]
        lines += [f"- `{f['element']}`: {cell(f['error'])}" for f in report["failures"]]
        lines.append("")
    if automerge:
        lines.append("Merges itself once Validate and the full build + boot test pass.")
    elif majors:
        lines.append("Major version update (" + ", ".join(f"`{m}`" for m in majors) + "): a person reviews and merges this PR.")
    else:
        lines.append("A person reviews and merges this group.")
    return "\n".join(lines) + "\n"


def fetch_branch(branch: str) -> str:
    probe = run("git", "ls-remote", "--exit-code", "--heads", REMOTE, branch, check=False)
    if probe.returncode == 2:
        return ""
    if probe.returncode != 0:
        raise RuntimeError(f"git ls-remote failed for {branch}: {probe.stderr.strip()}")
    ref = f"refs/remotes/{REMOTE}/{branch}"
    run("git", "fetch", "--quiet", REMOTE, f"+refs/heads/{branch}:{ref}", check=True)
    return ref


def foreign_commits(remote_ref: str, base: str) -> list[str]:
    log = git("log", f"{REMOTE}/{base}..{remote_ref}", "--format=%h %ae")
    return [line for line in log.splitlines() if not line.endswith(BOT_EMAIL)]


def ensure_labels(names: list[str]) -> None:
    existing = set(gh("label", "list", "--limit", "200", "--json", "name", "--jq", ".[].name").split())
    for name in names:
        if name not in existing:
            color, description = LABELS[name]
            gh("label", "create", name, "--color", color, "--description", description)


def publish(report: dict, base: str, run_url: str, policy: sources.Policy | None = None) -> int:
    policy = policy or sources.load_policy()
    group = report["group"]
    settings = policy.groups[group]
    branch = f"auto/update-{group}"
    existing = gh("pr", "list", "--head", branch, "--state", "open", "--json", "number", "--jq", ".[0].number // empty")

    remote_ref = fetch_branch(branch)
    foreign = foreign_commits(remote_ref, base) if remote_ref else []
    if foreign:
        print(f"::warning::{branch} has non-bot commits ({', '.join(foreign)}); leaving alone.")
        return 0

    if not report["updates"]:
        if existing and not report.get("failures") and not report.get("deferred") and not report.get("skipped"):
            gh("pr", "close", existing, "--delete-branch", "--comment", "Nothing left to update.")
            print(f"Closed #{existing}")
        return 0

    git("checkout", "-B", branch)
    for update in report["updates"]:
        git("add", "-A", "--", *update["files"])
        details = "\n".join(x for x in (update["note"], update["links"]) if x)
        git("commit", "--quiet", "-m", commit_title(update), *(["-m", details] if details else []))
    if leftover := git("status", "--porcelain", "--untracked-files=no"):
        raise SystemExit(f"Changes outside reported updates:\n{leftover}")

    if not (existing and remote_ref and run("git", "diff", "--quiet", remote_ref, "HEAD", check=False).returncode == 0):
        if remote_ref:
            remote_sha = git("rev-parse", remote_ref)
            git("push", f"--force-with-lease=refs/heads/{branch}:{remote_sha}", REMOTE, f"HEAD:refs/heads/{branch}")
        else:
            git("push", REMOTE, f"HEAD:refs/heads/{branch}")

    majors = [u["element"] for u in report["updates"] if u.get("major")]
    automerge = settings.automerge and not majors
    labels = ["dependencies", "build"]
    ensure_labels(labels)
    pr_title, pr_body = title(report, settings.title), body(report, group, automerge, run_url, majors)
    if existing:
        gh("pr", "edit", existing, "--title", pr_title, "--body-file", "-",
           *[a for name in labels for a in ("--add-label", name)], input=pr_body)
        pr_ref = existing
        print(f"Updated #{existing}")
    else:
        url = gh("pr", "create", "--base", base, "--head", branch, "--title", pr_title,
                 "--body-file", "-", *[a for name in labels for a in ("--label", name)], input=pr_body)
        pr_ref = url
        print(f"Opened {url}")
    if automerge:
        gh("pr", "merge", pr_ref, "--auto", "--rebase", "--delete-branch")
    elif existing:
        run("gh", "pr", "merge", existing, "--disable-auto", check=False)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--base", default="main")
    parser.add_argument("--run-url", default="")
    args = parser.parse_args(argv)
    return publish(json.loads(args.report.read_text()), args.base, args.run_url)


if __name__ == "__main__":
    sys.exit(main())
