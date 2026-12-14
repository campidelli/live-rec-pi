"""Pick a USB drive to record to. SD card and eMMC are never candidates.

Uses sysfs, /proc/mounts and the mount(2)/umount2(2) system calls through
ctypes, so no external tools are needed.
"""

import ctypes
import dataclasses
import errno
import logging
import os
import re
import shutil

SYS_BLOCK = "/sys/block"
PROC_MOUNTS = "/proc/mounts"
FILESYSTEMS = ("vfat", "exfat", "ext4")
MS_NOATIME = 1024
MNT_DETACH = 2
PROBE_NAME = ".live-rec-pi-probe"

log = logging.getLogger("live_rec_pi")
_libc = None


@dataclasses.dataclass(frozen=True)
class Partition:
    name: str  # sda1, or sda for a stick formatted without a partition table
    ro: bool

    @property
    def dev(self):
        return f"/dev/{self.name}"


@dataclasses.dataclass(frozen=True)
class Drive:
    partition: Partition
    mountpoint: str


class DriveRejected(Exception):
    """The drive cannot be recorded to; the message says why."""


def _read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return default


def _realpath(path):
    return os.path.realpath(path).replace("\\", "/")


def usb_partitions(sys_block=SYS_BLOCK):
    """Partitions of disks attached over USB, in a stable order."""
    try:
        disks = sorted(os.listdir(sys_block))
    except FileNotFoundError:
        return []

    found = []
    for disk in disks:
        disk_dir = os.path.join(sys_block, disk)
        # A USB disk's sysfs path runs through its USB host and port nodes; mmcblk* never does.
        if "/usb" not in _realpath(disk_dir):
            continue
        disk_ro = _read(os.path.join(disk_dir, "ro")) == "1"
        parts = sorted(e for e in os.listdir(disk_dir)
                       if os.path.exists(os.path.join(disk_dir, e, "partition")))
        if not parts:
            found.append(Partition(disk, disk_ro))
        for part in parts:
            found.append(Partition(part, disk_ro or _read(os.path.join(disk_dir, part, "ro")) == "1"))
    return found


def _unescape(field):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def mounts(proc_mounts=PROC_MOUNTS):
    """{device: [mountpoints]} from /proc/mounts."""
    table = {}
    try:
        with open(proc_mounts, encoding="utf-8") as f:
            for line in f:
                fields = line.split()
                if len(fields) >= 2:
                    table.setdefault(_unescape(fields[0]), []).append(_unescape(fields[1]))
    except FileNotFoundError:
        pass
    return table


def _call(name, *args):
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL("libc.so.6", use_errno=True)  # not find_library: it may spawn ldconfig
        _libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
                                ctypes.c_ulong, ctypes.c_void_p]
        _libc.umount2.argtypes = [ctypes.c_char_p, ctypes.c_int]
    if getattr(_libc, name)(*args) == 0:
        return 0
    return ctypes.get_errno()


def mount(dev, target):
    os.makedirs(target, exist_ok=True)
    errors = []
    for fs in FILESYSTEMS:
        err = _call("mount", dev.encode(), target.encode(), fs.encode(), MS_NOATIME, None)
        if err == 0:
            log.info("mounted %s at %s (%s)", dev, target, fs)
            return fs
        errors.append(f"{fs}: {os.strerror(err)}")
    raise DriveRejected(f"cannot mount {dev}: {'; '.join(errors)}")


def detach(target):
    """Lazy unmount; works even when the device is already gone."""
    err = _call("umount2", target.encode(), MNT_DETACH)
    if err not in (0, errno.EINVAL, errno.ENOENT):
        log.warning("could not detach %s: %s", target, os.strerror(err))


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


def prepare(partition, cfg, mount_table):
    """Mount (if needed) and check a partition. Returns the mountpoint or raises DriveRejected."""
    if partition.ro:
        raise DriveRejected(f"{partition.dev} is read-only")

    target = os.path.join(cfg.mount_root, partition.name)
    mounted = mount_table.get(partition.dev, [])
    if mounted:
        mountpoint = mounted[0]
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
        if any(target in points for points in mount_table.values()):
            detach(target)  # stale mount of another device at our mount point
        mount(partition.dev, target)
        mountpoint = target
        check_writable(mountpoint)

    free_mb = check_free(mountpoint, cfg.min_free_mb)
    log.debug("%s at %s: %d MB free", partition.dev, mountpoint, free_mb)
    return mountpoint


def select_drive(cfg, sys_block=SYS_BLOCK, proc_mounts=PROC_MOUNTS):
    """(Drive, None) for the first qualifying USB drive, else (None, reason)."""
    partitions = usb_partitions(sys_block)
    if not partitions:
        return None, "no USB drive found"
    table = mounts(proc_mounts)
    reasons = []
    for partition in partitions:
        try:
            return Drive(partition, prepare(partition, cfg, table)), None
        except DriveRejected as e:
            reasons.append(str(e))
    return None, "; ".join(reasons)
