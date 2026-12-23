"""Tests for the unified multi-image `tools.solstice_build` package."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tools.solstice_build import doctor
from tools.solstice_build.config import ImageConfig

ROOT = Path(__file__).resolve().parents[1]


class SolsticeBuildTests(unittest.TestCase):
    def test_repo_passes_static_doctor_checks(self):
        self.assertEqual(doctor.check_image_toml(ROOT), [])
        self.assertEqual(doctor.check_systemd_units(ROOT), [])
        self.assertEqual(doctor.check_overlay_symlinks(ROOT), [])
        self.assertEqual(doctor.check_os_release_and_sudoers(ROOT), [])

    def test_image_config_loads_declaratively(self):
        cfg = ImageConfig.load(ROOT)
        self.assertEqual(cfg.name, "mercury")
        self.assertEqual(cfg.target, "oci/mercury.bst")
        self.assertIn("@sha256:", cfg.bst2_image)
        self.assertIn("@sha256:", cfg.chunkah_image)

    def test_doctor_catches_oneshot_with_invalid_restart(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            unit = root / "files/system/usr/lib/systemd/system/mercury-bad.service"
            unit.parent.mkdir(parents=True)
            unit.write_text("[Service]\nType=oneshot\nRestart=always\n", encoding="utf-8")
            errs = doctor.check_systemd_units(root)
            self.assertEqual(len(errs), 1)
            self.assertIn("Type=oneshot cannot set Restart=always", errs[0])

    def test_doctor_catches_broken_mercury_unit_symlink(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wants = root / "files/system/usr/lib/systemd/system/timers.target.wants"
            wants.mkdir(parents=True)
            (wants / "mercury-missing.timer").symlink_to("../mercury-missing.timer")
            errs = doctor.check_overlay_symlinks(root)
            self.assertEqual(len(errs), 1)
            self.assertIn("broken symlink", errs[0])

    def test_doctor_catches_stale_ostree_ref_and_duplicate_sudoers(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            os_rel = root / "include/os-release.yml"
            os_rel.parent.mkdir(parents=True)
            os_rel.write_text('IMAGE_REF: "ostree-image-signed:docker://example"\n', encoding="utf-8")
            sudoers = root / "files/system/etc/sudoers.d/mercury-bootc"
            sudoers.parent.mkdir(parents=True)
            sudoers.write_text(
                "%wheel ALL=(root) NOPASSWD: /usr/bin/bootc upgrade, /usr/sbin/bootc upgrade\n",
                encoding="utf-8",
            )
            errs = doctor.check_os_release_and_sudoers(root)
            self.assertEqual(len(errs), 2)


if __name__ == "__main__":
    unittest.main()
