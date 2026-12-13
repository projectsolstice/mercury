"""Cargo.lock conversion stays offline and preserves each dependency's identity."""

import unittest

from scripts.generate_cargo_sources import cargo_source


class CargoTests(unittest.TestCase):
    def test_registry_git_and_workspace(self):
        sha = "a" * 64
        commit = "b" * 40
        packages = [
            {"name": "local", "version": "0.1.0"},
            {"name": "zlib", "version": "1.2.3", "checksum": sha,
             "source": "registry+https://github.com/rust-lang/crates.io-index"},
            {"name": "driver", "version": "0.1.0",
             "source": f"git+https://example.org/driver.git?tag=v1%2Btest#{commit}"},
        ]
        self.assertEqual(cargo_source(reversed(packages)), cargo_source(packages))
        self.assertEqual(cargo_source(packages), f'''- kind: cargo2
  url: crates:crates
  ref:
  - kind: git
    name: "driver"
    version: "0.1.0"
    repo: "https://example.org/driver.git"
    commit: "{commit}"
    query: {{"tag": "v1+test"}}
  - kind: registry
    name: "zlib"
    version: "1.2.3"
    sha: "{sha}"''')

    def test_never_silently_drop_unpinned_or_unknown_sources(self):
        for source in ("registry+https://github.com/rust-lang/crates.io-index",
                       "registry+https://example.org", "git+https://example.org/repo#main"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                cargo_source([{"name": "example", "version": "1.0.0", "source": source}])
