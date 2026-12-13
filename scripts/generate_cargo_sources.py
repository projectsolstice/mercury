"""Print the cargo2 entry for an element's sources list, without fetching crates."""

import argparse
import json
from pathlib import Path
import re
import tomllib
from urllib.parse import parse_qsl, urlsplit


def crate_ref(package):
    source = package["source"]
    name = package["name"]
    identity = {"name": name, "version": package["version"]}
    if source == "registry+https://github.com/rust-lang/crates.io-index":
        checksum = package.get("checksum", "")
        if not re.fullmatch("[0-9a-f]{64}", checksum):
            raise ValueError(f"{name} needs a SHA-256 checksum")
        return {"kind": "registry", **identity, "sha": checksum}

    if source.startswith("git+"):
        url = urlsplit(source.removeprefix("git+"))
        if not url.hostname or not re.fullmatch("[0-9a-f]{40}", url.fragment):
            raise ValueError(f"{name} needs a Git repository and full commit")
        ref = {"kind": "git", **identity, "repo": url._replace(query="", fragment="").geturl(),
               "commit": url.fragment}
        if url.query:
            ref["query"] = dict(parse_qsl(url.query, strict_parsing=True))
        return ref

    raise ValueError(f"{name} uses unsupported source {source}")


def cargo_source(packages):
    refs = [crate_ref(p) for p in packages if "source" in p]
    if not refs:
        raise ValueError("no external dependencies in lockfile")
    # Match cargo2.track ordering. JSON strings are valid YAML scalars, even
    # for names like 'true' or tags containing punctuation.
    lines = ["- kind: cargo2", "  url: crates:crates", "  ref:"]
    for ref in sorted(refs, key=lambda r: (r["name"], r["version"], r.get("repo", ""), r.get("commit", ""))):
        lines.append(f"  - kind: {ref['kind']}")
        for key, value in ref.items():
            if key != "kind":
                lines.append(f"    {key}: {json.dumps(value)}")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lockfile", type=Path)
    args = parser.parse_args()
    try:
        with args.lockfile.open("rb") as stream:
            print(cargo_source(tomllib.load(stream)["package"]))
    except (OSError, KeyError, ValueError) as error:
        parser.error(str(error))
