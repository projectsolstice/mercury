"""Unit tests for the offline installer. All storage commands are mocked."""

from contextlib import ExitStack, redirect_stdout
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = (Path(__file__).resolve().parents[1]
          / "files/system/shared/usr/libexec/mercury/mercury-install")
loader = SourceFileLoader("mercury_install", str(SCRIPT))
installer = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(installer)
GIB = 1024 ** 3


def device(name, kind="disk", **fields):
    return {"name": name, "path": f"/dev/{name}", "type": kind,
            "size": 32 * GIB, "ro": False, **fields}


def passphrase_pipe(value):
    reader, writer = os.pipe()
    with os.fdopen(writer, "wb") as stream:
        stream.write(value)
    return reader


class DiskTests(unittest.TestCase):
    def test_lsblk_fallback_and_disk_filtering(self):
        devices = [
            device("vda", children=[
                device("vda3", "part", pkname="vda",
                       children=[device("dm-0", "crypt")]),
            ]),
            device("vdb", children=[device("vdb1", "part")]),
            device("loop0", "loop"),
            device("zram0"),
            device("sr0", "rom"),
            device("fd0", "disk"),
            device("sdb", ro="1"),
            device("sdc", size=0),
            device("nvme0n1", model=" NVMe ", serial=" A1 ", tran="nvme",
                   children=[device("nvme0n1p1", "part", size=GIB,
                                    fstype="vfat", label="MERCURY_ESP")]),
            device("vdc", tran="virtio", children=[device("vdc1", "part", size=10 * GIB)]),
            device("sda", tran="sata", rm=1, rota=True,
                   children=[device("sda1", "part", size=GIB, fstype="ext4")]),
        ]
        sources = {"/": b"/dev/dm-0[/root]\n",
                   "/run/initramfs/live": b"/dev/loop0\n",
                   "/iso/mercury.iso": b"/dev/vdb1\n"}

        def run(args, **kwargs):
            if args[0] == "lsblk":
                if "MOUNTPOINTS" in args[-1]:
                    return subprocess.CompletedProcess(args, 1, b"")
                return subprocess.CompletedProcess(args, 0, json.dumps({"blockdevices": devices}).encode())
            self.assertEqual(args[:4], ("findmnt", "-n", "-o", "SOURCE"))
            return subprocess.CompletedProcess(args, 0, sources.get(args[-1], b""))

        output = io.StringIO()
        with (patch.object(installer.subprocess, "run", side_effect=run) as commands,
              patch.object(Path, "read_text", autospec=True, return_value="/iso/mercury.iso\n") as backing,
              redirect_stdout(output)):
            self.assertEqual(installer.main(["list-disks", "--json"]), 0)
        columns = "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,RM,RO,TRAN,ROTA,MOUNTPOINT,MOUNTPOINTS,FSTYPE,LABEL,PKNAME"
        self.assertEqual(commands.call_args_list[0].args[0], ("lsblk", "-J", "-b", "-o", columns))
        self.assertEqual(commands.call_args_list[1].args[0],
                         ("lsblk", "-J", "-b", "-o", columns.replace(",MOUNTPOINTS", "")))
        backing.assert_called_once_with(Path("/sys/class/block/loop0/loop/backing_file"))
        self.assertIn(("findmnt", "-n", "-o", "SOURCE", "--target", "/iso/mercury.iso"),
                      [call.args[0] for call in commands.call_args_list])
        disks = json.loads(output.getvalue())["disks"]
        self.assertEqual([disk["path"] for disk in disks], ["/dev/nvme0n1", "/dev/vdc", "/dev/sda"])
        self.assertEqual(disks[0], {
            "path": "/dev/nvme0n1", "name": "nvme0n1", "model": "NVMe", "serial": "A1",
            "size_bytes": 32 * GIB, "removable": False, "transport": "nvme", "rotational": False,
            "partitions": [{"path": "/dev/nvme0n1p1", "size_bytes": GIB,
                            "fstype": "vfat", "label": "MERCURY_ESP"}],
        })
        self.assertEqual(disks[1]["partitions"][0]["path"], "/dev/vdc1")
        self.assertEqual(disks[2]["partitions"][0]["fstype"], "ext4")
        self.assertTrue(disks[2]["removable"])
        self.assertTrue(disks[2]["rotational"])

    def test_whole_disk_and_loop_validation(self):
        devices = [
            device("vda", children=[device("vda1", "part")]),
            device("vdb"),
            device("sda", children=[device("sda1", "part", mountpoints=["/home"])]),
            device("loop0", "loop"),
        ]
        with (patch.object(installer, "lsblk", return_value=devices),
              patch.object(installer, "backing_disks", return_value={"/dev/vdb"}),
              patch.object(installer, "is_block_device", side_effect=lambda path: path != "/dev/null")):
            for path in ("/dev/vda1", "/dev/vdb", "/dev/null", "/dev/sda", "/dev/loop0"):
                with self.subTest(path=path), self.assertRaises(installer.InstallError):
                    installer.validate_disk(path, False, 512)
            self.assertFalse(installer.validate_disk("/dev/vda", False, 512))
            self.assertTrue(installer.validate_disk("/dev/loop0", True, 512))

    def test_partition_paths(self):
        for disk, first, second in (
            ("nvme0n1", "nvme0n1p1", "nvme0n1p2"),
            ("mmcblk0", "mmcblk0p1", "mmcblk0p2"),
            ("loop0", "loop0p1", "loop0p2"),
            ("vda", "vda1", "vda2"),
            ("sda", "sda1", "sda2"),
        ):
            with self.subTest(disk=disk):
                self.assertEqual(installer.partition_path(f"/dev/{disk}", 1), f"/dev/{first}")
                self.assertEqual(installer.partition_path(f"/dev/{disk}", 2), f"/dev/{second}")

    def test_partition_script(self):
        self.assertEqual(installer.partition_script(768), (
            b'label: gpt\n\n'
            b'size=768M, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="MERCURY_ESP"\n'
            b'type=4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709, name="mercury-root"\n'
        ))


class ValidationTests(unittest.TestCase):
    def test_read_passphrase(self):
        for raw, expected in ((b" pass \n", b" pass "), (b"pass\r\n", b"pass"),
                              (b"pass\n\n", b"pass\n"), (b"pass\r", b"pass\r"),
                              (b"\xff", b"\xff")):
            with self.subTest(raw=raw):
                self.assertEqual(installer.read_passphrase(passphrase_pipe(raw)), expected)
        for raw in (b"", b"\n", b"\r\n"):
            with self.subTest(raw=raw), self.assertRaisesRegex(installer.InstallError, "empty"):
                installer.read_passphrase(passphrase_pipe(raw))

    def test_encryption_requires_passphrase_fd(self):
        for options in (["--encrypt"], ["--passphrase-fd", "3"]):
            args = ["run", "--json", "--disk", "/dev/vda", *options]
            output = io.StringIO()
            with (patch.object(installer.os, "geteuid", return_value=0),
                  patch.object(installer.subprocess, "run") as commands,
                  redirect_stdout(output)):
                self.assertEqual(installer.main(args), 1)
                commands.assert_not_called()
            events = [json.loads(line) for line in output.getvalue().splitlines()]
            self.assertEqual([event["event"] for event in events], ["stage", "error"])
            self.assertEqual(events[1]["stage"], "validate")
            self.assertIn("--passphrase-fd", events[1]["message"])

    def test_requires_root_before_subprocesses(self):
        with (patch.object(installer.os, "geteuid", return_value=1000),
              patch.object(installer.subprocess, "run") as commands,
              redirect_stdout(io.StringIO()) as output):
            self.assertEqual(installer.main(["run", "--json", "--disk", "/dev/vda"]), 1)
        commands.assert_not_called()
        self.assertIn("requires root", output.getvalue())

    def test_rejects_missing_source_before_subprocesses(self):
        args = installer.parse_args(["run", "--disk", "/dev/vda",
                                     "--source-imgref", "oci:/no-such-layout"])
        with (patch.object(installer.os, "geteuid", return_value=0),
              self.assertRaisesRegex(installer.InstallError, "OCI image layout")):
            installer.validate_options(args)

    def test_mount_parent_outside_tmp(self):
        self.assertEqual(installer.MOUNT_PARENT, Path("/run/mercury-install"))
        self.assertNotIn(installer.MOUNT_PARENT.parts[:2], (("/", "tmp"), ("/", "var")))

    def test_hostname(self):
        for name in ("mercury", "MERCURY-42", "3.example", "x" * 63, "a.b-c.example"):
            with self.subTest(name=name):
                self.assertTrue(installer.valid_hostname(name))
        for name in ("", "a b", "a_b", "-bad", "bad-", "a..b", "a.", "a/b", "é",
                     "mercury\n", "x" * 64, ".".join(["x" * 63] * 4)):
            with self.subTest(name=name):
                self.assertFalse(installer.valid_hostname(name))


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.workspace / "oci"
        self.source.mkdir()
        (self.source / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
        (self.source / "index.json").write_text("{}")
        self.profiles = self.workspace / "profiles"
        self.profiles.mkdir()
        self.wifi = b"[connection]\nid=wifi\ntype=wifi\n[wifi-security]\npsk=test\n"
        (self.profiles / "wifi.nmconnection").write_bytes(self.wifi)
        (self.profiles / "ethernet.nmconnection").write_text("[connection]\ntype=ethernet\n")
        (self.profiles / "misplaced.nmconnection").write_text("[connection]\ntype=ethernet\n[wifi]\ntype=wifi\n")
        (self.profiles / "default.nmconnection").write_text("[DEFAULT]\ntype=wifi\n[connection]\n")
        (self.profiles / "ignored.conf").write_bytes(self.wifi)
        self.temp_dirs = []
        self.mnt = None
        self.deploy = None
        self.settings = {}
        self.calls = []
        self.failure = None
        self.loop = False
        self.target_disk = "/dev/vda"
        self.stdout = io.StringIO()

    def mkdtemp(self, **kwargs):
        kwargs["dir"] = self.workspace
        path = tempfile_mkdtemp(**kwargs)
        self.temp_dirs.append(Path(path))
        return path

    def run_command(self, args, **kwargs):
        self.calls.append((args, kwargs))
        self.assertIn(kwargs["stdout"], (subprocess.PIPE, installer.sys.stderr))
        data = b""
        if args[0] == "lsblk":
            name = self.target_disk.removeprefix("/dev/")
            data = json.dumps({"blockdevices": [device(name, "loop" if self.loop else "disk")]}).encode()
        elif args[:2] == ("cryptsetup", "luksUUID"):
            data = b"luks-uuid\n"
        elif args[0] == "blkid":
            data = b"root-uuid\n"
        elif args[:3] == ("mount", "-t", "btrfs"):
            self.mnt = Path(args[-1])
        elif args[:3] == ("bootc", "install", "mount"):
            self.deploy = Path(args[-1])
            (self.deploy / "etc").mkdir()
        elif args[:2] == ("umount", "-R"):
            for path in self.deploy.rglob("*"):
                if path.is_file():
                    self.settings[str(path.relative_to(self.deploy))] = (
                        path.read_bytes(), stat.S_IMODE(path.stat().st_mode),
                    )
            shutil.rmtree(self.deploy / "etc")
        elif args[0] == "umount" and Path(args[-1]) == self.mnt:
            shutil.rmtree(self.mnt / "boot")
        if self.failure and args[:len(self.failure[0])] == self.failure[0]:
            raise self.failure[1]
        return subprocess.CompletedProcess(args, 0, data)

    def run_install(self, *extra):
        argv = [
            "run", "--json", "--disk", self.target_disk, "--hostname", "mercury-lab",
            "--esp-size-mib", "768", "--source-imgref", f"oci:{self.source}:latest",
            "--extra-karg", "quiet", "--extra-karg", "loglevel=3", *extra,
        ]
        with ExitStack() as patches:
            patches.enter_context(patch.object(installer, "WIFI_DIRECTORY", self.profiles))
            patches.enter_context(patch.object(installer, "MOUNT_PARENT", self.workspace))
            patches.enter_context(patch.object(installer.os, "geteuid", return_value=0))
            ownership = patches.enter_context(patch.object(installer.os, "fchown"))
            patches.enter_context(patch.object(installer.shutil, "which", side_effect=lambda name: name))
            patches.enter_context(patch.object(installer.tempfile, "mkdtemp", side_effect=self.mkdtemp))
            patches.enter_context(patch.object(installer, "is_block_device", return_value=True))
            patches.enter_context(patch.object(installer, "lock_disk"))
            patches.enter_context(patch.object(installer.subprocess, "run", side_effect=self.run_command))
            patches.enter_context(redirect_stdout(self.stdout))
            status = installer.main(argv)
        for call in ownership.call_args_list:
            self.assertEqual(call.args[1:], (0, 0))
        self.assertFalse(any(path.exists() for path in self.temp_dirs))
        return status, [json.loads(line) for line in self.stdout.getvalue().splitlines()]

    def assert_install(self, encrypted):
        options = []
        if encrypted:
            options.extend(("--encrypt", "--passphrase-fd", str(passphrase_pipe(b"test pass\r\n"))))
        status, events = self.run_install(*options)
        self.assertEqual(status, 0)
        commands = [args for args, kwargs in self.calls]
        esp, root = "/dev/vda1", "/dev/vda2"
        root_block = root
        stages = [("validate", 5), ("partition", 15)]
        kargs = ["--karg", "systemd.firstboot=no"]
        cleanup = [("umount", str(self.mnt / "boot/efi")), ("umount", str(self.mnt))]
        if encrypted:
            stages.append(("encrypt", 25))
            crypt_calls = [(args, kwargs) for args, kwargs in self.calls if args[0] == "cryptsetup"]
            luks_format, luks_uuid, luks_open, luks_close = [args for args, kwargs in crypt_calls]
            mapper = luks_open[-1]
            self.assertTrue(mapper.startswith("mercury-install-root-"))
            self.assertEqual(luks_format, (
                "cryptsetup", "luksFormat", "--type", "luks2", "--pbkdf", "argon2id",
                "--batch-mode", "--key-file", "-", root,
            ))
            self.assertEqual(luks_uuid, ("cryptsetup", "luksUUID", root))
            self.assertEqual(luks_open, ("cryptsetup", "open", "--allow-discards",
                                         "--key-file", "-", root, mapper))
            self.assertEqual(luks_close, ("cryptsetup", "close", mapper))
            self.assertEqual(crypt_calls[0][1]["input"], b"test pass")
            self.assertEqual(crypt_calls[2][1]["input"], b"test pass")
            cleanup.append(luks_close)
            root_block = f"/dev/mapper/{mapper}"
            kargs.extend(("--karg", "rd.luks.name=luks-uuid=mercury-root",
                          "--karg", "rd.luks.options=luks-uuid=discard"))
        else:
            self.assertFalse(any(args[0] == "cryptsetup" for args in commands))
        stages.extend([("format", 35), ("mount", 45), ("install", 50),
                       ("configure", 88), ("finalize", 95)])
        self.assertEqual([(event["stage"], event["percent"]) for event in events[:-1]], stages)
        self.assertTrue(all(event["event"] == "stage" for event in events[:-1]))
        self.assertEqual(events[-1], {
            "event": "complete", "percent": 100, "disk": "/dev/vda", "encrypted": encrypted,
            "esp_part": esp, "root_part": root, "luks_uuid": "luks-uuid" if encrypted else None,
            "root_uuid": "root-uuid", "target_imgref": "ghcr.io/projectsolstice/mercury:latest",
            "wifi_profiles_copied": 1,
        })
        self.assertIn(("wipefs", "-a", "/dev/vda"), commands)
        sfdisk = ("sfdisk", "--wipe", "always", "--wipe-partitions", "always", "/dev/vda")
        self.assertEqual(self.calls[commands.index(sfdisk)][1]["input"], installer.partition_script(768))
        self.assertIn(("partprobe", "/dev/vda"), commands)
        self.assertIn(("partx", "-u", "/dev/vda"), commands)
        self.assertIn(("mkfs.vfat", "-F", "32", "-n", "MERCURY_ESP", esp), commands)
        self.assertIn(("mkfs.btrfs", "-f", "-L", "mercury-root", root_block), commands)
        self.assertIn(("blkid", "-s", "UUID", "-o", "value", root_block), commands)
        self.assertIn(("mount", "-t", "btrfs", "-o", "compress=zstd:1", root_block, str(self.mnt)), commands)
        self.assertIn(("mount", "-t", "vfat", esp, str(self.mnt / "boot/efi")), commands)
        kargs.extend(("--karg", "quiet", "--karg", "loglevel=3"))
        self.assertIn((
            "bootc", "install", "to-filesystem", "--source-imgref", f"oci:{self.source}:latest",
            "--target-imgref", "ghcr.io/projectsolstice/mercury:latest", "--bootloader", "systemd",
            "--skip-fetch-check", "--skip-finalize", *kargs, str(self.mnt),
        ), commands)
        self.assertIn(("bootc", "install", "mount", "--sysroot", str(self.mnt),
                       "--latest", str(self.deploy)), commands)
        self.assertEqual(commands[-(len(cleanup) + 2):], [
            ("umount", "-R", str(self.deploy)), ("sync",), *cleanup,
        ])
        self.assertEqual(self.settings, {
            "etc/NetworkManager/system-connections/wifi.nmconnection": (self.wifi, 0o600),
            "etc/hostname": (b"mercury-lab\n", 0o644),
        })

    def test_unencrypted_install(self):
        self.assert_install(False)

    def test_encrypted_install(self):
        self.assert_install(True)

    def test_loop_and_wifi_opt_out(self):
        self.loop = True
        self.target_disk = "/dev/loop0"
        status, events = self.run_install("--allow-loop", "--generic-image", "--no-wifi-handoff")
        self.assertEqual(status, 0)
        self.assertEqual(events[-1]["root_part"], "/dev/loop0p2")
        self.assertEqual(events[-1]["wifi_profiles_copied"], 0)
        partprobe = next(kwargs for args, kwargs in self.calls if args[0] == "partprobe")
        self.assertFalse(partprobe["check"])
        bootc_cmd = next(args for args, kwargs in self.calls if args[:3] == ("bootc", "install", "to-filesystem"))
        self.assertIn("--generic-image", bootc_cmd)
        self.assertEqual(self.settings, {"etc/hostname": (b"mercury-lab\n", 0o644)})

    def test_cleanup_when_bootc_install_fails(self):
        self.failure = (("bootc", "install", "to-filesystem"),
                        subprocess.CalledProcessError(1, "bootc"))
        status, events = self.run_install("--encrypt", "--passphrase-fd", str(passphrase_pipe(b"test")))
        self.assertEqual(status, 1)
        self.assertEqual(events[-1]["event"], "error")
        self.assertEqual(events[-1]["stage"], "install")
        commands = [args for args, kwargs in self.calls]
        self.assertEqual(commands[-3:-1], [("umount", str(self.mnt / "boot/efi")),
                                           ("umount", str(self.mnt))])
        self.assertEqual(commands[-1][:2], ("cryptsetup", "close"))

    def test_cleanup_on_interrupt_after_deployment_mount(self):
        with patch.object(installer, "write_config", side_effect=KeyboardInterrupt):
            status, events = self.run_install()
        self.assertEqual(status, 1)
        self.assertEqual(events[-1], {"event": "error", "stage": "configure",
                                      "message": "Installation interrupted"})
        self.assertEqual([args for args, kwargs in self.calls[-3:]], [
            ("umount", "-R", str(self.deploy)),
            ("umount", str(self.mnt / "boot/efi")),
            ("umount", str(self.mnt)),
        ])


tempfile_mkdtemp = tempfile.mkdtemp


if __name__ == "__main__":
    unittest.main()
