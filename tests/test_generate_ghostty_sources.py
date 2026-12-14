import threading
import unittest
from unittest.mock import patch

from scripts import generate_ghostty_sources as ggs


class GenerateGhosttySourcesTests(unittest.TestCase):
    def test_render_downloads_concurrently_and_preserves_sorted_order(self):
        graph = {
            "hash-z": {"name": "zlib", "url": "https://deps.example/zlib.tar.gz"},
            "hash-a": {"name": "arocc", "url": "https://deps.example/arocc.tar.gz"},
            "hash-m": {"name": "miniz", "url": "https://deps.example/miniz.tar.gz"},
        }
        aliases = [("https://deps.example/", "ghostty_deps")]
        barrier = threading.Barrier(3, timeout=5)

        def fake_download(url):
            barrier.wait()
            return f"sha-{url.rsplit('/', 1)[-1]}"

        with patch.object(ggs, "download", side_effect=fake_download):
            rendered = ggs.render(graph, aliases, max_workers=3)

        expected = (
            ggs.BEGIN
            + "  # arocc (hash-a)\n  - kind: remote\n    url: ghostty_deps:arocc.tar.gz\n    ref: sha-arocc.tar.gz\n    directory: zig-deps\n\n"
            + "  # miniz (hash-m)\n  - kind: remote\n    url: ghostty_deps:miniz.tar.gz\n    ref: sha-miniz.tar.gz\n    directory: zig-deps\n\n"
            + "  # zlib (hash-z)\n  - kind: remote\n    url: ghostty_deps:zlib.tar.gz\n    ref: sha-zlib.tar.gz\n    directory: zig-deps\n\n"
            + ggs.END
        )
        self.assertEqual(rendered, expected)


if __name__ == "__main__":
    unittest.main()
