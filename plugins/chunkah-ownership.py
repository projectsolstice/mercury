"""Emit Chunkah component ownership TSV for a BuildStream compose artifact."""

import os
import posixpath

from buildstream import Element, ElementError
from buildstream.storage.directory import FileType

_INTERVAL_HINTS = (
    ("mercury/", "weekly"),
    ("gnome/gnome-shell", "weekly"),
    ("gnome/mutter", "weekly"),
    ("gnome/gdm", "weekly"),
    ("gnome/nautilus", "weekly"),
)
_FALLBACK = ("mercury.integration", "monthly")


def _interval(component):
    for prefix, interval in _INTERVAL_HINTS:
        if prefix in component:
            return interval
    return "monthly"


def _rel(path):
    if not path or path.startswith("/"):
        raise ElementError(f"unsafe staged path: {path!r}")
    norm = posixpath.normpath(path)
    if norm == "." or norm == ".." or norm.startswith("../"):
        raise ElementError(f"unsafe staged path: {path!r}")
    return norm


def _walk_entries(directory, prefix=""):
    for name in directory:
        if name in ("", ".", "..") or "/" in name:
            raise ElementError(f"unsafe staged path: {name!r}")
        rel = f"{prefix}/{name}" if prefix else name
        ft = directory.stat(name, follow_symlinks=False).file_type
        if ft == FileType.DIRECTORY:
            yield from _walk_entries(directory.open_directory(name, create=False), rel)
        elif ft in (FileType.REGULAR_FILE, FileType.SYMLINK):
            yield rel


class ChunkahOwnershipElement(Element):
    BST_MIN_VERSION = "2.5"
    BST_STRICT_REBUILD = True
    BST_FORBID_RDEPENDS = True
    BST_FORBID_SOURCES = True
    BST_RUN_COMMANDS = False

    def configure(self, node):
        node.validate_keys(["metadata-path", "layer-dependency", "provenance-dependencies"])
        self.metadata_path = _rel(node.get_str("metadata-path", default="ownership/manifest.tsv"))
        self.layer_name = node.get_str("layer-dependency")
        self.provenance_names = set(node.get_str_list("provenance-dependencies"))
        if not self.layer_name or not self.provenance_names:
            raise ElementError("chunkah-ownership requires layer-dependency and provenance-dependencies")
        if self.layer_name in self.provenance_names:
            raise ElementError("layer-dependency must not appear in provenance-dependencies")

    def preflight(self):
        names = {dep.name for dep in self.dependencies(recurse=False)}
        unknown = ({self.layer_name} | self.provenance_names) - names
        if unknown:
            raise ElementError(f"chunkah-ownership dependencies not declared: {sorted(unknown)}")

    def get_unique_key(self):
        return {
            "metadata-path": self.metadata_path,
            "layer-dependency": self.layer_name,
            "provenance-dependencies": sorted(self.provenance_names),
        }

    def configure_sandbox(self, sandbox):
        pass

    def stage(self, sandbox):
        direct = list(self.dependencies(recurse=False))
        layers = [d for d in direct if d.name == self.layer_name]
        prov_roots = [d for d in direct if d.name in self.provenance_names]
        if len(layers) != 1 or len(prov_roots) != len(self.provenance_names):
            raise ElementError("chunkah-ownership dependency set is incomplete")
        self._provenance = list(self.dependencies(selection=prov_roots))
        with self.timed_activity("Staging compose layer", silent_nested=True):
            self.stage_dependency_artifacts(sandbox, selection=layers, path="ownership-layer")

    def assemble(self, sandbox):
        claims = {}
        for dep in self._provenance:
            owner = (dep.name, _interval(dep.name))
            for path in dep.compute_manifest(include=[], exclude=[], orphans=True):
                claims[_rel(path)] = owner

        basedir = sandbox.get_virtual_directory()
        layer = basedir.open_directory("ownership-layer", create=False)
        lines = ["# path\tcomponent\tinterval\n"]
        for path in sorted(_walk_entries(layer)):
            comp, interval = claims.get(path, _FALLBACK)
            lines.append(f"/{path}\t{comp}\t{interval}\n")

        artifact = basedir.open_directory("buildstream/ownership-output", create=True)
        parent = posixpath.dirname(self.metadata_path)
        if parent:
            artifact.open_directory(parent, create=True)
        with artifact.open_file(self.metadata_path, mode="w") as out:
            out.write("".join(lines))
        return os.path.join(os.sep, "buildstream", "ownership-output")


def setup():
    return ChunkahOwnershipElement
