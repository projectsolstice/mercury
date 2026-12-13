import datetime
import unittest

from scripts import prune_bst_cache as prune


class UriTests(unittest.TestCase):
    # URIs as the cache proxy logged them for these elements and keys.
    def test_uri_matches_the_proxy_for_each_project(self):
        cases = {
            ("deps.bst", "9" * 64): f"mercury/deps/{'9' * 64}",
            ("system/network.bst", "e" * 64): f"mercury/system-network/{'e' * 64}",
            ("freedesktop-sdk.bst:bootstrap/symlinks.bst", "b" * 64):
                f"freedesktop-sdk/bootstrap-symlinks/{'b' * 64}",
            ("gnome-build-meta.bst:core/gnome-control-center.bst", "c" * 64):
                f"gnome/core-gnome-control-center/{'c' * 64}",
            ("gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/numactl.bst", "d" * 64):
                f"freedesktop-sdk-extra/components-numactl/{'d' * 64}",
            ("gnome-build-meta.bst:freedesktop-sdk.bst:components/gzip.bst", "f" * 64):
                f"freedesktop-sdk/components-gzip/{'f' * 64}",
        }
        for (element, key), suffix in cases.items():
            with self.subTest(element=element):
                self.assertEqual(prune.artifact_uri(element, key), prune.URI_PREFIX + suffix)

    def test_unresolved_keys_are_refused(self):
        with self.assertRaises(ValueError):
            prune.live_tags(["deps.bst||--------"])
        with self.assertRaises(KeyError):
            prune.live_tags(["unknown.bst:x.bst||" + "a" * 64])

    def test_only_old_versions_without_a_live_tag_are_stale(self):
        live = prune.live_tags(["deps.bst||" + "a" * 64])
        tag = next(iter(live))
        now = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)

        def version(id_, tags, days):
            stamp = (now - datetime.timedelta(days=days)).isoformat().replace("+00:00", "Z")
            return {"id": id_, "updated_at": stamp, "metadata": {"container": {"tags": tags}}}

        versions = [version(1, [tag], 90), version(2, ["0" * 64], 90),
                    version(3, ["0" * 64], 5), version(4, [], 90), version(5, [tag, "1" * 64], 90)]
        stale = prune.stale_versions(versions, live, now, 30)
        self.assertEqual([v["id"] for v in stale], [2, 4])


if __name__ == "__main__":
    unittest.main()
