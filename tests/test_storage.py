import json
import os
import tempfile
import unittest
from unittest import mock

from live_rec_pi import config, storage


def lsblk(*disks):
    return json.dumps({"blockdevices": list(disks)})


def disk(name, tran, children=None, ro=False, mountpoints=(None,)):
    d = {"name": name, "tran": tran, "ro": ro, "mountpoints": list(mountpoints)}
    if children is not None:
        d["children"] = children
    return d


def part(name, mountpoints=(None,), ro=False):
    return {"name": name, "tran": None, "ro": ro, "mountpoints": list(mountpoints)}


class DiscoveryTest(unittest.TestCase):
    def test_only_usb_selected(self):
        found = storage.usb_partitions(lsblk(
            disk("mmcblk0", "mmc", [part("mmcblk0p1", ["/boot"]), part("mmcblk0p2", ["/"])]),
            disk("sda", "usb", [part("sda1")])))
        self.assertEqual(found, [storage.Partition("sda1", False)])

    def test_mmc_never_selected(self):
        self.assertEqual(storage.usb_partitions(lsblk(disk("mmcblk1", None, [part("mmcblk1p1")]))), [])

    def test_disk_without_partition_table(self):
        self.assertEqual(storage.usb_partitions(lsblk(disk("sda", "usb"))), [storage.Partition("sda", False)])

    def test_read_only_disk_old_lsblk_strings(self):
        found = storage.usb_partitions(lsblk(disk("sda", "usb", [part("sda1", ro="0")], ro="1")))
        self.assertEqual(found, [storage.Partition("sda1", True)])

    def test_mountpoints_kept(self):
        found = storage.usb_partitions(lsblk(disk("sda", "usb", [part("sda1", ["/media/my stick"])])))
        self.assertEqual(found[0].mountpoints, ("/media/my stick",))

    def test_stable_order(self):
        found = storage.usb_partitions(lsblk(disk("sdb", "usb", [part("sdb1")]),
                                             disk("sda", "usb", [part("sda2"), part("sda1")])))
        self.assertEqual([p.name for p in found], ["sda1", "sda2", "sdb1"])


class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.mountpoint = tempfile.mkdtemp()
        self.mounted = storage.Partition("sda1", False, (self.mountpoint,))

    def test_writable_drive_accepted(self):
        cfg = config.Config(min_free_mb=1)
        self.assertEqual(storage.prepare(self.mounted, cfg), self.mountpoint)
        self.assertFalse(os.path.exists(os.path.join(self.mountpoint, storage.PROBE_NAME)))

    def test_below_minimum_rejected_as_full(self):
        with self.assertRaisesRegex(storage.DriveRejected, "drive full"):
            storage.prepare(self.mounted, config.Config(min_free_mb=10**12))

    def test_read_only_rejected(self):
        with self.assertRaisesRegex(storage.DriveRejected, "read-only"):
            storage.prepare(storage.Partition("sda1", True), config.Config())

    def test_unwritable_rejected(self):
        with mock.patch("builtins.open", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaisesRegex(storage.DriveRejected, "not writable"):
                storage.prepare(self.mounted, config.Config())

    def test_unmounted_drive_is_mounted_under_mount_root(self):
        root = tempfile.mkdtemp()
        with mock.patch.object(storage, "_run") as run:
            mountpoint = storage.prepare(storage.Partition("sda1", False), config.Config(mount_root=root, min_free_mb=1))
        target = os.path.join(root, "sda1")
        self.assertEqual(mountpoint, target)
        self.assertEqual(run.call_args_list, [mock.call("umount", "-l", target),
                                              mock.call("mount", "-o", "noatime", "/dev/sda1", target)])

    def test_mount_failure_rejects_with_reason(self):
        def run(*args):
            if args[0] == "mount":
                raise storage.DriveRejected("mount ... failed: wrong fs type")
        with mock.patch.object(storage, "_run", side_effect=run):
            with self.assertRaisesRegex(storage.DriveRejected, "wrong fs type"):
                storage.prepare(storage.Partition("sda1", False), config.Config(mount_root=tempfile.mkdtemp()))


class SelectTest(unittest.TestCase):
    def test_no_usb_drive(self):
        self.assertEqual(storage.select_drive(config.Config(), lsblk(disk("mmcblk0", "mmc", [part("mmcblk0p1")]))),
                         (None, "no USB drive found"))

    def test_missing_lsblk(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            drive, reason = storage.select_drive(config.Config())
        self.assertIsNone(drive)
        self.assertIn("lsblk not found", reason)

    def test_first_qualifying_drive(self):
        good = tempfile.mkdtemp()
        drive, reason = storage.select_drive(config.Config(min_free_mb=1), lsblk(
            disk("sda", "usb", [part("sda1", ro=True)]),
            disk("sdb", "usb", [part("sdb1", [good])])))
        self.assertIsNone(reason)
        self.assertEqual((drive.partition.name, drive.mountpoint), ("sdb1", good))


if __name__ == "__main__":
    unittest.main()
