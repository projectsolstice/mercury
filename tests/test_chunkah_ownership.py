import importlib.util
from pathlib import Path
import sys
import types
import unittest


def _load_plugin():
    fake_bst = types.ModuleType("buildstream")

    class FakeElement:
        pass

    class FakeElementError(Exception):
        pass

    fake_bst.Element = FakeElement
    fake_bst.ElementError = FakeElementError

    fake_storage = types.ModuleType("buildstream.storage")
    fake_dir = types.ModuleType("buildstream.storage.directory")

    class FakeFileType:
        DIRECTORY = 1
        REGULAR_FILE = 2
        SYMLINK = 3

    fake_dir.FileType = FakeFileType

    saved = {
        name: sys.modules.get(name)
        for name in ("buildstream", "buildstream.storage", "buildstream.storage.directory")
    }
    sys.modules["buildstream"] = fake_bst
    sys.modules["buildstream.storage"] = fake_storage
    sys.modules["buildstream.storage.directory"] = fake_dir
    try:
        plugin_path = Path(__file__).resolve().parents[1] / "plugins/chunkah-ownership.py"
        spec = importlib.util.spec_from_file_location("chunkah_ownership", plugin_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod, FakeFileType, FakeElementError
    finally:
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


class _Stat:
    def __init__(self, file_type):
        self.file_type = file_type


class _FakeDirectory:
    def __init__(self, entries, file_type_enum):
        self._entries = entries
        self._ft = file_type_enum
        self.stat_calls = []

    def __iter__(self):
        return iter(self._entries)

    def stat(self, name, follow_symlinks=False):
        assert "/" not in name, f"expected single-component stat, got {name!r}"
        self.stat_calls.append(name)
        val = self._entries[name]
        if isinstance(val, _FakeDirectory):
            return _Stat(self._ft.DIRECTORY)
        return _Stat(val)

    def open_directory(self, name, create=False):
        assert "/" not in name, f"expected single-component open_directory, got {name!r}"
        return self._entries[name]


class ChunkahOwnershipTests(unittest.TestCase):
    def test_walk_entries_traverses_per_directory_and_sorts_lexicographically(self):
        mod, ft, _ = _load_plugin()
        root = _FakeDirectory(
            {
                "foo-bar": ft.REGULAR_FILE,
                "foo": _FakeDirectory(
                    {
                        "baz": ft.REGULAR_FILE,
                        "link": ft.SYMLINK,
                        "empty": _FakeDirectory({}, ft),
                    },
                    ft,
                ),
            },
            ft,
        )
        entries = sorted(mod._walk_entries(root))
        self.assertEqual(entries, ["foo-bar", "foo/baz", "foo/link"])
        self.assertEqual(set(root.stat_calls), {"foo-bar", "foo"})

    def test_rel_rejects_unsafe_paths(self):
        mod, _, err = _load_plugin()
        self.assertEqual(mod._rel("usr/bin/foo"), "usr/bin/foo")
        self.assertEqual(mod._rel("usr//bin/./foo"), "usr/bin/foo")
        for bad in ("", ".", "..", "/etc/passwd", "../escape", "a/../../escape"):
            with self.subTest(path=bad), self.assertRaises(err):
                mod._rel(bad)


if __name__ == "__main__":
    unittest.main()
