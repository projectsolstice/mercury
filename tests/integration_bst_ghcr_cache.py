"""End-to-end tests for scripts/bst_ghcr_cache.py.

Needs grpcio and BuildStream's protos, so it runs inside the bst2 container:
`just test-cache-proxy`. A fake OCI registry (with a bearer-token challenge,
like ghcr) runs in-process; no network access is needed.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import tempfile
import threading
import typing
import unittest
import uuid

import grpc

import bst_ghcr_cache as cache
from buildstream._protos.build.bazel.remote.asset.v1 import (
    remote_asset_pb2,
    remote_asset_pb2_grpc,
)
from buildstream._protos.build.bazel.remote.execution.v2 import (
    remote_execution_pb2 as re_pb2,
)
from buildstream._protos.build.bazel.remote.execution.v2 import (
    remote_execution_pb2_grpc as re_grpc,
)
from buildstream._protos.google.bytestream import bytestream_pb2, bytestream_pb2_grpc
from buildstream._protos.google.rpc import code_pb2

TOKEN = "test-bearer"


class FakeRegistry(http.server.BaseHTTPRequestHandler):
    blobs: typing.ClassVar[dict[str, bytes]] = {}
    manifests: typing.ClassVar[dict[str, bytes]] = {}
    uploads: typing.ClassVar[dict[str, bool]] = {}
    head_counts: typing.ClassVar[dict[str, int]] = {}

    def log_message(self, *args):
        pass

    def _send(self, code, body=b"", headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _authorized(self):
        if self.path.startswith("/token"):
            return True
        if self.headers.get("Authorization") == f"Bearer {TOKEN}":
            return True
        host = self.headers["Host"]
        self._send(401, headers={"WWW-Authenticate": f'Bearer realm="http://{host}/token",service="fake"'})
        return False

    def _body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_GET(self):
        if self.path.startswith("/cdn/"):
            # Blob CDN must never receive the registry Bearer token.
            if self.headers.get("Authorization"):
                return self._send(400)
            body = self.blobs.get(self.path.removeprefix("/cdn/"))
            return self._send(200, body) if body is not None else self._send(404)
        if not self._authorized():
            return
        if self.path.startswith("/token"):
            return self._send(200, json.dumps({"token": TOKEN}).encode())
        if m := re.match(r"/v2/[^?]+/tags/list", self.path):
            if not self.manifests:
                return self._send(404)
            return self._send(200, json.dumps({"tags": sorted(self.manifests)}).encode())
        if m := re.match(r"/v2/.+/manifests/(.+)$", self.path):
            body = self.manifests.get(m.group(1))
            return self._send(200, body) if body else self._send(404)
        if m := re.match(r"/v2/.+/blobs/(sha256:[0-9a-f]+)$", self.path):
            digest = m.group(1)
            if digest not in self.blobs:
                return self._send(404)
            # Mimic GHCR's 307 redirect to a separate blob CDN host.
            port = self.server.server_address[1]
            return self._send(307, headers={"Location": f"http://localhost:{port}/cdn/{digest}"})
        self._send(404)

    def do_HEAD(self):
        if not self._authorized():
            return
        if m := re.match(r"/v2/.+/blobs/(sha256:[0-9a-f]+)$", self.path):
            digest = m.group(1)
            self.head_counts[digest] = self.head_counts.get(digest, 0) + 1
            return self._send(200 if digest in self.blobs else 404)
        self._send(404)

    def do_POST(self):
        if not self._authorized():
            return
        self._body()
        upload = uuid.uuid4().hex
        self.uploads[upload] = True
        self._send(202, headers={"Location": f"/v2/repo/blobs/uploads/{upload}"})

    def do_PUT(self):
        if not self._authorized():
            return
        body = self._body()
        if m := re.match(r"/v2/.+/blobs/uploads/(\w+)\?digest=(.+)$", self.path):
            digest = m.group(2).replace("%3A", ":")
            assert digest == "sha256:" + hashlib.sha256(body).hexdigest()
            self.blobs[digest] = body
            return self._send(201)
        if m := re.match(r"/v2/.+/manifests/(.+)$", self.path):
            self.manifests[m.group(1)] = body
            return self._send(201)
        self._send(400)


def put_blob(objects: str, data: bytes) -> re_pb2.Digest:
    h = hashlib.sha256(data).hexdigest()
    path = os.path.join(objects, h[:2], h[2:])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return re_pb2.Digest(hash=h, size_bytes=len(data))


class CacheProxyTest(unittest.TestCase):
    def setUp(self):
        FakeRegistry.blobs, FakeRegistry.manifests, FakeRegistry.head_counts = {}, {}, {}
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeRegistry)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.repo = f"127.0.0.1:{self.httpd.server_address[1]}/owner/cache"
        self.tmp = tempfile.TemporaryDirectory()
        self.servers = []

    def tearDown(self):
        for s in self.servers:
            s.stop(0)
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def proxy(self, name: str, push: bool, upstreams: list[str] | None = None):
        local = os.path.join(self.tmp.name, name, "cas")
        os.makedirs(os.path.join(local, "objects"))
        blobs = cache.Blobs(local, os.path.join(self.tmp.name, name, "store"))
        registry = cache.Registry(self.repo, "user", "secret", push)
        packs = cache.PackCache(registry, blobs, push, upstreams or [], None)
        server, port = cache.build_server(packs, blobs, "127.0.0.1:0")
        server.start()
        self.servers.append(server)
        self.addCleanup(lambda: channel.close())
        channel = grpc.insecure_channel(f"127.0.0.1:{port}")
        return os.path.join(local, "objects"), channel, port

    def test_push_then_pull_in_a_fresh_cache(self):
        objects, channel, _ = self.proxy("builder", push=True)
        big = os.urandom(3 * cache.CHUNK + 17)
        f1 = put_blob(objects, b"hello\n")
        f2 = put_blob(objects, big)
        sub = re_pb2.Directory(files=[re_pb2.FileNode(name="big", digest=f2)])
        sub_d = put_blob(objects, sub.SerializeToString())
        root = re_pb2.Directory(
            files=[re_pb2.FileNode(name="hello", digest=f1)],
            directories=[re_pb2.DirectoryNode(name="sub", digest=sub_d)],
        )
        root_d = put_blob(objects, root.SerializeToString())
        meta = put_blob(objects, b"metadata")
        art = put_blob(objects, b"artifact-proto")
        uris = [
            "urn:fdc:buildstream.build:2020:artifact:mercury/apps-thing/" + "a" * 64,
            "urn:fdc:buildstream.build:2020:artifact:mercury/apps-thing/" + "b" * 64,
        ]

        push = remote_asset_pb2_grpc.PushStub(channel)
        push.PushBlob(
            remote_asset_pb2.PushBlobRequest(
                uris=uris, blob_digest=art, references_blobs=[meta], references_directories=[root_d]
            )
        )
        self.assertEqual(set(FakeRegistry.manifests), {cache.tag_for(u) for u in uris})

        # Nothing is missing on the builder: blobs come from casd's store.
        cas = re_grpc.ContentAddressableStorageStub(channel)
        missing = cas.FindMissingBlobs(re_pb2.FindMissingBlobsRequest(blob_digests=[f1, f2, art]))
        self.assertEqual(list(missing.missing_blob_digests), [])

        _, fresh, _ = self.proxy("consumer", push=False)
        fetch = remote_asset_pb2_grpc.FetchStub(fresh)
        resp = fetch.FetchBlob(remote_asset_pb2.FetchBlobRequest(uris=[uris[1]]))
        self.assertEqual(resp.status.code, code_pb2.OK)
        self.assertEqual(resp.blob_digest, art)

        cas = re_grpc.ContentAddressableStorageStub(fresh)
        read = cas.BatchReadBlobs(re_pb2.BatchReadBlobsRequest(digests=[f1, meta, art]))
        self.assertEqual([r.data for r in read.responses], [b"hello\n", b"metadata", b"artifact-proto"])
        tree = list(cas.GetTree(re_pb2.GetTreeRequest(root_digest=root_d)))
        self.assertEqual(sum(len(t.directories) for t in tree), 2)

        bs = bytestream_pb2_grpc.ByteStreamStub(fresh)
        data = b"".join(
            r.data for r in bs.Read(bytestream_pb2.ReadRequest(resource_name=f"blobs/{f2.hash}/{f2.size_bytes}"))
        )
        self.assertEqual(data, big)

        miss = fetch.FetchBlob(
            remote_asset_pb2.FetchBlobRequest(uris=["urn:fdc:buildstream.build:2020:artifact:x/y/" + "c" * 64])
        )
        self.assertEqual(miss.status.code, code_pb2.NOT_FOUND)

    def test_sources_are_never_pushed(self):
        objects, channel, _ = self.proxy("builder", push=True)
        d = put_blob(objects, re_pb2.Directory().SerializeToString())
        push = remote_asset_pb2_grpc.PushStub(channel)
        for uri in (
            "urn:fdc:buildstream.build:2020:source:local/" + "d" * 64,
            "urn:fdc:buildstream.build:2020:source:" + "e" * 64,
        ):
            with self.assertRaises(grpc.RpcError) as ctx:
                push.PushDirectory(remote_asset_pb2.PushDirectoryRequest(uris=[uri], root_directory_digest=d))
            self.assertEqual(ctx.exception.code(), grpc.StatusCode.PERMISSION_DENIED)
        self.assertEqual(FakeRegistry.manifests, {})

    def test_read_only_proxy_refuses_pushes(self):
        objects, channel, _ = self.proxy("reader", push=False)
        art = put_blob(objects, b"artifact")
        push = remote_asset_pb2_grpc.PushStub(channel)
        with self.assertRaises(grpc.RpcError) as ctx:
            push.PushBlob(
                remote_asset_pb2.PushBlobRequest(
                    uris=["urn:fdc:buildstream.build:2020:artifact:m/e/" + "f" * 64], blob_digest=art
                )
            )
        self.assertEqual(ctx.exception.code(), grpc.StatusCode.PERMISSION_DENIED)

    def test_push_skips_when_upstream_has_strong_key(self):
        up_objects, up_channel, up_port = self.proxy("upstream", push=True)
        up_art = put_blob(up_objects, b"upstream-artifact")
        strong = "urn:fdc:buildstream.build:2020:artifact:gnome/sdk-ok/" + "1" * 64
        weak = "urn:fdc:buildstream.build:2020:artifact:gnome/sdk-ok/" + "2" * 64
        remote_asset_pb2_grpc.PushStub(up_channel).PushBlob(
            remote_asset_pb2.PushBlobRequest(uris=[strong, weak], blob_digest=up_art)
        )
        FakeRegistry.manifests.clear()

        objects, channel, _ = self.proxy("builder", push=True, upstreams=[f"http://127.0.0.1:{up_port}"])
        art = put_blob(objects, b"upstream-artifact")
        remote_asset_pb2_grpc.PushStub(channel).PushBlob(
            remote_asset_pb2.PushBlobRequest(uris=[strong, weak], blob_digest=art)
        )
        self.assertEqual(FakeRegistry.manifests, {})

    def test_push_caches_when_upstream_only_has_weak_key(self):
        # Upstream has an older artifact sharing only the weak key (uris[1]);
        # strict builds pull by strong key (uris[0]), so we must still cache it.
        up_objects, up_channel, up_port = self.proxy("upstream", push=True)
        up_art = put_blob(up_objects, b"older-upstream-artifact")
        old_strong = "urn:fdc:buildstream.build:2020:artifact:gnome/sdk-xwayland-satellite/" + "3" * 64
        new_strong = "urn:fdc:buildstream.build:2020:artifact:gnome/sdk-xwayland-satellite/" + "4" * 64
        shared_weak = "urn:fdc:buildstream.build:2020:artifact:gnome/sdk-xwayland-satellite/" + "5" * 64
        remote_asset_pb2_grpc.PushStub(up_channel).PushBlob(
            remote_asset_pb2.PushBlobRequest(uris=[old_strong, shared_weak], blob_digest=up_art)
        )
        FakeRegistry.manifests.clear()

        objects, channel, _ = self.proxy("builder", push=True, upstreams=[f"http://127.0.0.1:{up_port}"])
        art = put_blob(objects, b"new-local-artifact")
        remote_asset_pb2_grpc.PushStub(channel).PushBlob(
            remote_asset_pb2.PushBlobRequest(uris=[new_strong, shared_weak], blob_digest=art)
        )
        self.assertEqual(
            set(FakeRegistry.manifests), {cache.tag_for(new_strong), cache.tag_for(shared_weak)}
        )

    def test_fetch_skips_layer_download_when_root_is_local(self):
        objects, channel, _ = self.proxy("builder", push=True)
        art = put_blob(objects, b"already-local-artifact")
        uri = "urn:fdc:buildstream.build:2020:artifact:gnome/sdk-local/" + "6" * 64
        remote_asset_pb2_grpc.PushStub(channel).PushBlob(
            remote_asset_pb2.PushBlobRequest(uris=[uri], blob_digest=art)
        )
        FakeRegistry.blobs.clear()

        warm_objects, warm_channel, _ = self.proxy("warm", push=True)
        put_blob(warm_objects, b"already-local-artifact")
        resp = remote_asset_pb2_grpc.FetchStub(warm_channel).FetchBlob(
            remote_asset_pb2.FetchBlobRequest(uris=[uri])
        )
        self.assertEqual(resp.status.code, code_pb2.OK)
        self.assertEqual(resp.blob_digest, art)

    def test_empty_config_blob_checked_only_once_across_pushes(self):
        objects, channel, _ = self.proxy("builder", push=True)
        push = remote_asset_pb2_grpc.PushStub(channel)
        for i in range(3):
            art = put_blob(objects, f"artifact-{i}".encode())
            uri = f"urn:fdc:buildstream.build:2020:artifact:mercury/el-{i}/" + f"{i}" * 64
            push.PushBlob(remote_asset_pb2.PushBlobRequest(uris=[uri], blob_digest=art))
        self.assertEqual(FakeRegistry.head_counts.get(cache.EMPTY_CONFIG_DIGEST), 1)

    def test_degraded_index_falls_back_to_on_demand_manifest_probe(self):
        objects, channel, _ = self.proxy("builder", push=True)
        art = put_blob(objects, b"degraded-mode-artifact")
        uri = "urn:fdc:buildstream.build:2020:artifact:mercury/degraded/" + "7" * 64
        missing_uri = "urn:fdc:buildstream.build:2020:artifact:mercury/missing/" + "8" * 64
        remote_asset_pb2_grpc.PushStub(channel).PushBlob(
            remote_asset_pb2.PushBlobRequest(uris=[uri], blob_digest=art)
        )

        # Simulate a transient tags/list failure on proxy startup.
        local = os.path.join(self.tmp.name, "degraded", "cas")
        os.makedirs(os.path.join(local, "objects"))
        blobs = cache.Blobs(local, os.path.join(self.tmp.name, "degraded", "store"))
        registry = cache.Registry(self.repo, "user", "secret", push=False)
        registry.list_tags = lambda: (_ for _ in ()).throw(RuntimeError("502 bad gateway"))
        packs = cache.PackCache(registry, blobs, False, [], None)
        self.assertFalse(packs.index_complete)
        server, port = cache.build_server(packs, blobs, "127.0.0.1:0")
        server.start()
        self.servers.append(server)
        ch = grpc.insecure_channel(f"127.0.0.1:{port}")
        fetch = remote_asset_pb2_grpc.FetchStub(ch)

        hit = fetch.FetchBlob(remote_asset_pb2.FetchBlobRequest(uris=[uri]))
        self.assertEqual(hit.status.code, code_pb2.OK)
        self.assertEqual(hit.blob_digest, art)

        miss = fetch.FetchBlob(remote_asset_pb2.FetchBlobRequest(uris=[missing_uri]))
        self.assertEqual(miss.status.code, code_pb2.NOT_FOUND)
        self.assertIn(cache.tag_for(missing_uri), packs._misses)


if __name__ == "__main__":
    unittest.main()
