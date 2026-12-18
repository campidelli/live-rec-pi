"""Pick a USB drive to record to. SD card and eMMC are never candidates.

Uses util-linux's lsblk, mount and umount, the only external programs the app runs.
"""

import dataclasses
import json
import logging
import os
import shutil
import subprocess

PROBE_NAME = ".live-rec-pi-probe"

log = logging.getLogger("live_rec_pi")


@dataclasses.dataclass(frozen=True)
class Partition:
    name: str  # sda1, or sda for a stick formatted without a partition table
    ro: bool
    mountpoints: tuple = ()

    @property
    def dev(self):
        return f"/dev/{self.name}"


@dataclasses.dataclass(frozen=True)
class Drive:
    partition: Partition
    mountpoint: str


class DriveRejected(Exception):
    """The drive cannot be recorded to; the message says why."""


def _run(*args):
    """Run a util-linux tool; raises DriveRejected if it is missing, hangs or fails."""
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        raise DriveRejected(f"{args[0]} not found (install util-linux)") from None
    except subprocess.TimeoutExpired:
        raise DriveRejected(f"{' '.join(args)} did not finish") from None
    if result.returncode != 0:
        raise DriveRejected(f"{' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def usb_partitions(lsblk_json):
    """Partitions of disks attached over USB, in a stable order, from `lsblk --json` output."""
    found = []
    for disk in json.loads(lsblk_json).get("blockdevices", []):
        if disk.get("tran") != "usb":  # SD and eMMC report mmc or nothing
            continue
        disk_ro = disk.get("ro") in (True, "1")  # boolean in newer lsblk, "1"/"0" in older
        for part in disk.get("children") or [disk]:
            found.append(Partition(
                part["name"],
                disk_ro or part.get("ro") in (True, "1"),
                tuple(m for m in part.get("mountpoints") or [] if m)))
    return sorted(found, key=lambda p: p.name)


def mount(dev, target):
    os.makedirs(target, exist_ok=True)
    _run("mount", "-o", "noatime", dev, target)  # mount detects the filesystem itself
    log.info("mounted %s at %s", dev, target)


def detach(target):
    """Lazy unmount; works even when the device is already gone."""
    try:
        _run("umount", "-l", target)
    except DriveRejected:
        pass  # not mounted: nothing to detach


def check_writable(mountpoint):
    probe = os.path.join(mountpoint, PROBE_NAME)
    try:
        with open(probe, "wb") as f:
            f.write(b"ok")
            f.flush()
            os.fsync(f.fileno())
        os.remove(probe)
    except OSError as e:
        raise DriveRejected(f"{mountpoint} is not writable: {e.strerror}") from None


def check_free(mountpoint, min_free_mb):
    free_mb = shutil.disk_usage(mountpoint).free // 2**20
    if free_mb < min_free_mb:
        raise DriveRejected(f"drive full: {mountpoint} has {free_mb} MB free, minimum is {min_free_mb} MB")
    return free_mb


def prepare(partition, cfg):
    """Mount (if needed) and check a partition. Returns the mountpoint or raises DriveRejected."""
    if partition.ro:
        raise DriveRejected(f"{partition.dev} is read-only")

    target = os.path.join(cfg.mount_root, partition.name)
    if partition.mountpoints:
        mountpoint = partition.mountpoints[0]
        try:
            check_writable(mountpoint)
        except DriveRejected:
            if mountpoint != target:
                raise  # mounted by someone else; leave it alone
            # our mount is stale (the drive was pulled and plugged back in): redo it
            detach(target)
            mount(partition.dev, target)
            check_writable(target)
    else:
        detach(target)  # a pulled drive's stale mount may still sit on our mount point
        mount(partition.dev, target)
        mountpoint = target
        check_writable(mountpoint)

    free_mb = check_free(mountpoint, cfg.min_free_mb)
    log.debug("%s at %s: %d MB free", partition.dev, mountpoint, free_mb)
    return mountpoint


NO_DRIVE = "no USB drive found"  # nothing plugged in; any other reason means a drive was rejected


def select_drive(cfg, lsblk_json=None):
    """(Drive, None) for the first qualifying USB drive, else (None, reason)."""
    try:
        if lsblk_json is None:
            lsblk_json = _run("lsblk", "--json", "-o", "NAME,TRAN,RO,MOUNTPOINTS")
        partitions = usb_partitions(lsblk_json)
    except DriveRejected as e:
        return None, f"cannot list drives: {e}"
    if not partitions:
        return None, NO_DRIVE
    reasons = []
    for partition in partitions:
        try:
            mountpoint = prepare(partition, cfg)
        except DriveRejected as e:
            reasons.append(str(e))
            continue
        free_gb = shutil.disk_usage(mountpoint).free / 2**30
        log.info("USB drive found: %s, %.1f GB free", partition.dev, free_gb)
        return Drive(partition, mountpoint), None
    return None, "; ".join(reasons)
