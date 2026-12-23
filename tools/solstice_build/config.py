"""Declarative image configuration loaded from `image.toml`."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import tomllib

DEFAULT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class ImageConfig:
    root: Path
    name: str
    tag: str
    vendor: str
    registry: str
    target: str
    base_target: str
    stack_target: str
    cache_repo: str
    iso_label: str
    sbom_namespace: str
    sbom_organization: str
    cosign_identity_regexp: str
    bst2_image: str
    chunkah_image: str
    vm_ram_mb: int
    vm_cpus: int

    @property
    def image(self) -> str:
        return f"{self.name}:{self.tag}"

    @property
    def published_ref(self) -> str:
        return f"{self.registry}/{self.name}:{self.tag}"

    @property
    def sudo_cmd(self) -> list[str]:
        return [] if os.geteuid() == 0 else ["sudo"]

    def env_dict(self) -> dict[str, str]:
        env = os.environ.copy()
        env.setdefault("image_name", self.name)
        env.setdefault("image_tag", self.tag)
        env.setdefault("image", self.image)
        env.setdefault("secure_boot_signing", os.environ.get("BUILD_SECURE_BOOT_SIGNING", "false"))
        env.setdefault("base_dir", os.environ.get("BUILD_BASE_DIR", "."))
        env.setdefault("bst2_image", self.bst2_image)
        env.setdefault("chunkah_image", self.chunkah_image)
        env.setdefault("SUDO_CMD", "" if os.geteuid() == 0 else "sudo")
        env.setdefault("vm_ram", str(self.vm_ram_mb))
        env.setdefault("vm_cpus", str(self.vm_cpus))
        env.setdefault("OCI_IMAGE_CREATED", "")
        env.setdefault("OCI_IMAGE_REVISION", "")
        env.setdefault("OCI_IMAGE_VERSION", "")
        return env

    @classmethod
    def load(cls, root: Path = DEFAULT_ROOT) -> ImageConfig:
        data = tomllib.loads((root / "image.toml").read_text(encoding="utf-8"))
        img = data["image"]
        containers = data["containers"]
        vm = data.get("vm", {})
        return cls(
            root=root,
            name=os.environ.get("BUILD_IMAGE_NAME", img["name"]),
            tag=os.environ.get("BUILD_IMAGE_TAG", img.get("tag", "latest")),
            vendor=img["vendor"],
            registry=img["registry"],
            target=img["target"],
            base_target=img["base_target"],
            stack_target=img["stack_target"],
            cache_repo=os.environ.get("CACHE_REPO", img["cache_repo"]),
            iso_label=img.get("iso_label", f"{img['name'].upper()}_LIVE"),
            sbom_namespace=img["sbom_namespace"],
            sbom_organization=img["sbom_organization"],
            cosign_identity_regexp=img["cosign_identity_regexp"],
            bst2_image=os.environ.get("BST2_IMAGE", containers["bst2"]),
            chunkah_image=os.environ.get("CHUNKAH_IMAGE", containers["chunkah"]),
            vm_ram_mb=int(os.environ.get("VM_RAM", vm.get("ram_mb", 8192))),
            vm_cpus=int(os.environ.get("VM_CPUS", vm.get("cpus", 4))),
        )
