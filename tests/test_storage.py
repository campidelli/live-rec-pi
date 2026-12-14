import os
import tempfile
import unittest
from unittest import mock

from live_rec_pi import config, storage
from fakes import write

USB = "/sys/devices/platform/soc/xhci-hcd.0.auto/usb1/1-1/1-1:1.0/host0/target0:0:0/0:0:0:0/block/"
MMC = "/sys/devices/platform/soc/4020000.mmc/mmc_host/mmc0/mmc0:aaaa/block/"


def sys_block(disks):
    """disks: {name: (real path prefix, [partitions], ro)}. Returns (root, realpath fake)."""
    root = tempfile.mkdtemp()
    real = {}
    for disk, (prefix, parts, ro) in disks.items():
        write(os.path.join(root, disk, "ro"), "1" if ro else "0")
        real[os.path.join(root, disk)] = prefix + disk
        for part in parts:
            write(os.path.join(root, disk, part, "partition"), "1")
            write(os.path.join(root, disk, part, "ro"), "0")
    return root, lambda p: real.get(p, p)


class DiscoveryTest(unittest.TestCase):
    def partitions(self, disks):
        root, fake = sys_block(disks)
        with mock.patch.object(storage, "_realpath", fake):
            return storage.usb_partitions(root)

    def test_only_usb_selected(self):
        found = self.partitions({"mmcblk0": (MMC, ["mmcblk0p1", "mmcblk0p2"], False),
                                 "sda": (USB, ["sda1"], False)})
        self.assertEqual(found, [storage.Partition("sda1", False)])

    def test_mmc_never_selected(self):
        self.assertEqual(self.partitions({"mmcblk1": (MMC, ["mmcblk1p1"], False)}), [])

    def test_disk_without_partition_table(self):
        self.assertEqual(self.partitions({"sda": (USB, [], False)}), [storage.Partition("sda", False)])

    def test_read_only_disk(self):
        self.assertEqual(self.partitions({"sda": (USB, ["sda1"], True)}), [storage.Partition("sda1", True)])

    def test_stable_order(self):
        found = self.partitions({"sdb": (USB, ["sdb1"], False), "sda": (USB, ["sda2", "sda1"], False)})
        self.assertEqual([p.name for p in found], ["sda1", "sda2", "sdb1"])

    def test_mounts_unescaped(self):
        fd, path = tempfile.mkstemp()
        with os.fdopen(fd, "w") as f:
            f.write("/dev/sda1 /media/my\\040stick vfat rw 0 0\n/dev/mmcblk0p2 / ext4 rw 0 0\n")
        self.addCleanup(os.remove, path)
        self.assertEqual(storage.mounts(path)["/dev/sda1"], ["/media/my stick"])


class PrepareTest(unittest.TestCase):
    """Drives already mounted elsewhere, so no mount(2) is needed (that part is verified on the board)."""

    def setUp(self):
        self.mountpoint = tempfile.mkdtemp()
        self.table = {"/dev/sda1": [self.mountpoint]}

    def test_writable_drive_accepted(self):
        cfg = config.Config(min_free_mb=1)
        self.assertEqual(storage.prepare(storage.Partition("sda1", False), cfg, self.table), self.mountpoint)
        self.assertFalse(os.path.exists(os.path.join(self.mountpoint, storage.PROBE_NAME)))

    def test_below_minimum_rejected_as_full(self):
        cfg = config.Config(min_free_mb=10**12)
        with self.assertRaisesRegex(storage.DriveRejected, "drive full"):
            storage.prepare(storage.Partition("sda1", False), cfg, self.table)

    def test_read_only_rejected(self):
        with self.assertRaisesRegex(storage.DriveRejected, "read-only"):
            storage.prepare(storage.Partition("sda1", True), config.Config(), self.table)

    def test_unwritable_rejected(self):
        with mock.patch("builtins.open", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaisesRegex(storage.DriveRejected, "not writable"):
                storage.prepare(storage.Partition("sda1", False), config.Config(), self.table)

    def test_select_reports_no_drive(self):
        root, fake = sys_block({"mmcblk0": (MMC, ["mmcblk0p1"], False)})
        with mock.patch.object(storage, "_realpath", fake):
            self.assertEqual(storage.select_drive(config.Config(), root, "/nonexistent"),
                             (None, "no USB drive found"))


if __name__ == "__main__":
    unittest.main()
