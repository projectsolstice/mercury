#!/usr/bin/env python3
"""Publish one group's update report as a pull request.

Run by .github/workflows/update-sources.yml after scripts/update_sources.py
has edited the checkout of main. Commits each update on its own (so one can be
reverted alone) onto auto/update-<group>, force-pushes it, and opens or
refreshes the group's PR. The branch is rebuilt from main on every run.
"""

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
    "build": ("5319e7", "Run the full image build and boot test"),
    "automerge": ("0e8a16", "Merged automatically once the build and boot test pass"),
}


def run(*args: str, check: bool = True, input: str | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_AUTHOR_NAME": BOT_NAME, "GIT_AUTHOR_EMAIL": BOT_EMAIL,
           "GIT_COMMITTER_NAME": BOT_NAME, "GIT_COMMITTER_EMAIL": BOT_EMAIL}
    stdin = {"input": input} if input is not None else {"stdin": subprocess.DEVNULL}
    return subprocess.run(args, cwd=sources.ROOT, text=True, capture_output=True, check=check, env=env,
                          **stdin)


def git(*args: str, check: bool = True) -> str:
    return run("git", *args, check=check).stdout.strip()


def gh(*args: str, input: str | None = None) -> str:
    return run("gh", *args, input=input).stdout.strip()


def title(report: dict, group_title: str) -> str:
    updates = report["updates"]
    if len(updates) == 1:
        return commit_title(updates[0])
    return f"chore(deps): update {len(updates)} {group_title} sources"


def commit_title(update: dict) -> str:
    name = Path(update["element"]).stem
    change = f" {update['old']} -> {update['new']}" if update["old"] and update["new"] else ""
    return f"chore(deps): update {name}{change}"


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def body(report: dict, group: str, automerge: bool, run_url: str,
         majors: list[str] = ()) -> str:
    lines = [f"Automated source update for the **{group}** group"
             + (f" ([run]({run_url}))." if run_url else "."), ""]
    if report["updates"]:
        lines += ["| Element | Change | Links | Note |", "|---|---|---|---|"]
        for u in report["updates"]:
            change = f"`{u['old']}` → `{u['new']}`" if u["old"] and u["new"] else "re-pinned"
            if u.get("major"):
                change += " **major**"
            lines.append(f"| `{u['element']}` | {cell(change)} | {u['links']} | {cell(u['note'])} |")
        lines.append("")
    if report.get("deferred"):
        lines += ["**Waiting for release cooldown** (will open/merge automatically once mature):", ""]
        for d in report["deferred"]:
            change = f"`{d['old']}` → `{d['new']}`" if d.get("old") and d.get("new") else "update"
            lines.append(
                f"- `{d['element']}` ({cell(change)}): {d['age_days']:.1f}d old, "
                f"needs {d['min_age_days']}d"
            )
        lines.append("")
    if report["failures"]:
        lines += ["**Not updated** (kept at their current pins until a later run succeeds):", ""]
        lines += [f"- `{f['element']}`: {cell(f['error'])}" for f in report["failures"]]
        lines.append("")
    if automerge:
        lines.append("Merges itself once Validate and the full build + boot test pass.")
    elif majors:
        lines.append("Major version update (" + ", ".join(f"`{m}`" for m in majors)
                     + "): a person reviews and merges this PR. Hold the element back with "
                     "`UPDATES_SKIP` to let the rest merge itself.")
    else:
        lines.append("A person reviews and merges this group.")
    lines += ["", "Each update is its own commit, so one can be reverted alone. The branch is "
              "rebuilt from `main` on every run: to fix an update, push to `main` (or hold the "
              "element back with the `UPDATES_SKIP` variable), not to this branch."]
    return "\n".join(lines) + "\n"


def fetch_branch(branch: str) -> str:
    """Fetch the remote branch; return its ref, or "" when it does not exist."""
    ref = f"refs/remotes/{REMOTE}/{branch}"
    fetched = run("git", "fetch", "--quiet", REMOTE, f"+refs/heads/{branch}:{ref}", check=False)
    return ref if fetched.returncode == 0 else ""


def foreign_commits(remote_ref: str, base: str) -> list[str]:
    """Commits on the remote branch that the updater did not write."""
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
    existing = gh("pr", "list", "--head", branch, "--state", "open",
                  "--json", "number", "--jq", ".[0].number // empty")

    if not report["updates"]:
        if existing:
            gh("pr", "close", existing, "--delete-branch", "--comment",
               "Nothing to update any more: `main` already carries these pins.")
            print(f"Closed #{existing}: nothing left to update")
        else:
            print("No updates")
        return 0

    remote_ref = fetch_branch(branch)
    foreign = foreign_commits(remote_ref, base) if remote_ref else []
    if foreign:
        print(f"::warning::{branch} has commits the updater did not write ({', '.join(foreign)}); "
              "leaving it alone. Land the fix on main or delete the branch.")
        return 0

    git("checkout", "-B", branch)
    for update in report["updates"]:
        git("add", "-A", "--", *update["files"])
        message = commit_title(update)
        details = "\n".join(x for x in (update["note"], update["links"]) if x)
        git("commit", "--quiet", "-m", message, *(["-m", details] if details else []))
    leftover = git("status", "--porcelain", "--untracked-files=no")
    if leftover:
        raise SystemExit(f"Changes outside the reported updates:\n{leftover}")

    # Same tree as the open PR's branch: pushing again would only rerun CI.
    if existing and remote_ref and run("git", "diff", "--quiet", remote_ref, "HEAD",
                                       check=False).returncode == 0:
        print(f"{branch} already has these updates; not pushing")
    else:
        git("push", "--force", REMOTE, f"HEAD:refs/heads/{branch}")

    # A major version jump waits for a person even in an automerge group.
    majors = [u["element"] for u in report["updates"] if u.get("major")]
    automerge = settings.automerge and not majors
    labels = ["dependencies", "build"] + (["automerge"] if automerge else [])
    ensure_labels(labels)
    pr_title = title(report, settings.title)
    pr_body = body(report, group, automerge, run_url, majors)
    if existing:
        gh("pr", "edit", existing, "--title", pr_title, "--body-file", "-",
           *[a for name in labels for a in ("--add-label", name)], input=pr_body)
        print(f"Updated #{existing}")
    else:
        url = gh("pr", "create", "--base", base, "--head", branch, "--title", pr_title,
                 "--body-file", "-", *[a for name in labels for a in ("--label", name)],
                 input=pr_body)
        print(f"Opened {url}")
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
