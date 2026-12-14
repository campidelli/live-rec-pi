# Design

## Context

Greenfield project; see proposal.md for motivation and the specs for required behavior. Target is an ARM board (Raspberry Pi / Orange Pi) on Armbian, headless, with ALSA. Two Armbian facts shape the design:

- `/var/log` is RAM-backed (armbian-ramlog) and only synced periodically, so logs that must survive a power cut cannot live there.
- USB drives are not automounted by default.

The XR18 is a USB class-compliant 18x18 interface, so it appears as a normal ALSA card. An earlier prototype (`xr18_diagnostics.py` and `xr18_recorder.py` on the `feature/python` branch and the old `main`) identified it by matching name patterns against `arecord -l` output and read its parameters with `arecord --dump-hw-params`, falling back to `/proc/asound/cardN/stream0`. This design keeps the name matching and parameter rules but reads everything from `/proc/asound` directly. Its exact ALSA card ID, name and formats on the target board have not been verified yet (task 1).

## Goals / Non-Goals

**Goals:**
- One small, single-process service with no daemons besides systemd.
- Prefer Python and kernel interfaces (`/sys`, `/proc`) to external programs. The one exception is USB storage, which uses util-linux's `lsblk`, `mount` and `umount`: they always ship with Armbian and replace about 50 lines of sysfs walking and `ctypes` system calls.
- Lose at most one flush interval of audio on any failure.
- Use packages available from Debian/Armbian repositories only.

**Non-Goals:**
- Any UI, network control, OSC integration or start/stop button.
- Mixers other than the XR18 (the supported list is configurable, but only the XR18 is tested).
- Choosing which channels to record; all channels are always recorded.
- Splitting files to work around the 4 GB WAV/FAT32 limit (about 8 h per mono 24-bit 48 kHz file).
- Repairing files from a previous crash; the flush design makes them valid as written.

## Decisions

### Language: Python 3 with `python3-alsaaudio` and `python3-numpy`
Both are Python libraries shipped as Debian packages, so the installer gets them with `apt` and nothing is compiled on the board. Installing them with pip instead would likely need a compiler and ALSA headers on ARM (no prebuilt `pyalsaaudio` wheels are expected; check in task 1.3). numpy does the deinterleave and 32-to-24-bit conversion in a few vectorised calls, keeping per-sample work out of Python. 18 ch x 48 kHz is ~864k samples/s, well within numpy's range, but this is verified on the board in task 1.
- Alternative: C or Rust. Faster, but more code and a cross-build. Kept as the fallback if the task 1 test shows dropped audio.
- Alternative: `arecord -I`. Writes per-channel files but only fixes WAV headers on clean exit and can't produce the required names.

### Main loop is a simple state machine: WAITING <-> RECORDING
WAITING polls every `poll_interval` for a supported mixer and a qualifying drive. RECORDING runs until the mixer goes away or the drive is lost, then the session is closed and the loop returns to WAITING. Polling `/proc` and `lsblk` is used instead of udev events: it is simpler, has no extra dependency, and a 2 s delay before a session starts is acceptable.

### Device detection via `/proc/asound`
- **Candidates:** each card in `/proc/asound/cards` (number, card ID, card name) that has a capture PCM, i.e. a `/proc/asound/cardN/pcmDc/` directory; the device name comes from its `info` file. This is the same list `arecord -l` prints.
- **Match:** a candidate is the mixer when `"<card ID> <card name> <device name>"`, upper-cased, contains any pattern of a `supported_devices` entry. First match wins. Default patterns `XR18`, `X18`, `XAIR`, `X AIR`.
- **Parameters:** parsed from the `Capture:` section of `/proc/asound/cardN/stream0`, which lists format, channels and rates for every alt setting and can be read while the device is busy. Rate: 48000 if offered, else the first. Format preference: `S32_LE`, `S24_3LE`, `S16_LE`. No channel count or no supported format means the device is not usable, and the formats offered are logged.
- During recording, removal shows up as an ALSA read error (device gone), which ends the session.
- Alternative: match on USB vendor/product ID from sysfs. More precise, but the prototype never needed the product ID and it is not yet known; the name patterns are proven on real hardware.
- Alternative: query parameters by opening the PCM with `pyalsaaudio`. Fails when another process holds the device; `stream0` does not.
- The prototype also matched `BEHRINGER` and `MIDAS`. These are left out of the defaults because they would also match other interfaces from those brands (for example a 2-channel Behringer UMC); add them in the config if the XR18 turns out to report only a brand name.

### Storage selection via `lsblk`, `mount` and `umount`
One `lsblk --json -o NAME,TRAN,RO,MOUNTPOINTS` call lists every disk with its partitions, read-only state and mount points. Only disks with `tran` = `usb` are candidates; SD and eMMC report `mmc` or nothing, so they are excluded by construction. A disk with no partition table counts as one partition. Unmounted USB partitions are mounted by the service at `<mount_root>/<dev>` (default `/media/live-rec-pi/`) with `mount -o noatime`, which detects the filesystem itself (vfat, exFAT, ext4, NTFS where the kernel supports it). Writability is checked by creating and deleting a probe file; free space with `shutil.disk_usage`. Before mounting, any stale mount at the target path is detached with `umount -l`, since a pulled drive's mount no longer shows up in `lsblk`. A missing tool, a failure or a 30 s timeout rejects the drive with the reason. The service runs as root under systemd so it can mount; this is the simplest option on a single-purpose appliance.
- Alternative: sysfs, `/proc/mounts` and `mount(2)`/`umount2(2)` through `ctypes` (the first implementation). No external programs, but about 50 more lines, and it had to try each filesystem type itself.
- Alternative: udisks2. Adds a daemon and D-Bus dependency for little benefit here.

### Capture thread + bounded queue + writer thread
The capture thread only reads ALSA periods and puts them in a `queue.Queue` bounded to `buffer_seconds` of audio; it never touches the disk. The writer thread deinterleaves, writes to the 18 open WAV files, and every `flush_interval` patches the headers and `fsync`s. If the queue is full, the capture thread drops the period and counts it; the writer logs drops with time and length. ALSA overruns (capture fell behind) are logged the same way. This isolates capture from USB stick stalls during `fsync`.

### WAV writing: own header writer, patched on every flush
A 44-byte PCM header is written at open with zero lengths. On each flush, for every file: write pending audio, seek to the RIFF-size and data-size fields, write the current values, seek back to the end, `fsync`. A file cut at any moment is valid up to the last flush. Writing the header ourselves (a few lines with `struct`) is clearer than relying on the stdlib `wave` module's private header-patching behavior. Output is 24-bit PCM (`S24_LE` packed); if the device delivers `S32_LE`, the top 3 bytes of each sample are kept.

### Drive loss = EIO, ENODEV or ENOSPC on write/fsync
All three end the session the same way: log the reason (ENOSPC logs "drive full"), close handles without further writes to the drive, detach the mount with `umount -l`, return to WAITING. WAITING then only accepts a drive above `min_free_mb`, which prevents a start/fail loop on a full drive that is still plugged in.

### Logging: Python `logging` with three outputs
- Session file handler to `<session>/rec.log`.
- Session file handler to `<local_log_dir>/<session-name>.log`.
- Journal via stderr (systemd captures it).
- Outside sessions, a `RotatingFileHandler` writes `<local_log_dir>/waiting.log`, capped at `waiting_log_max_kb` with one backup.

The writer thread flushes and `fsync`s the file handlers on the same tick as audio, and at session end. A failing drive-side handler is removed on the first error, so logging continues to the local file and the journal. Retention deletes the oldest `rec_*.log` beyond `keep_local_logs` when a session starts. At session start the log records whether the clock is NTP-synchronised (the file `/run/systemd/timesync/synchronized` exists once systemd-timesyncd has synced), since the board may lack an RTC.

### Configuration: TOML at `/etc/live-rec-pi/config.toml`
Read with stdlib `tomllib` (Python 3.11+, which Armbian bookworm ships). Every key has a built-in default so the service runs with no config file. Keys: `poll_interval_s` (2), `flush_interval_s` (10), `buffer_seconds` (10), `min_free_mb` (1024), `local_log_dir` (`/var/lib/live-rec-pi/logs`), `keep_local_logs` (100), `waiting_log_max_kb` (1024), `mount_root` (`/media/live-rec-pi`), `supported_devices` (list of `{name, patterns}`; by default one entry, `XR18`, with patterns `XR18`, `X18`, `XAIR`, `X AIR`).

### Service: one Python package + systemd unit
The package uses the standard src layout, `src/live_rec_pi/`; the unit sets `PYTHONPATH=/opt/live-rec-pi/src`. `Restart=always` so a crash returns to WAITING after a few seconds. No .deb packaging in this change.

### Installer: `install.sh` in the repo root, run via `curl | sudo bash`
The user runs `curl -fsSL https://raw.githubusercontent.com/campidelli/live-rec-pi/main/install.sh | sudo bash`. The script is bash because it runs before the app's Python dependencies exist; Steps:
1. Checks: root, `systemctl` present, `/etc/debian_version` present, Python 3.11+, GitHub reachable. Fail before changing anything.
2. `apt-get install -y python3 python3-alsaaudio python3-numpy`.
3. Download the release tarball (latest release by default, or the tag in `LIVE_REC_PI_VERSION`, e.g. `curl ... | sudo LIVE_REC_PI_VERSION=v0.2.0 bash`) over HTTPS into a temp dir, then move it into `/opt/live-rec-pi` in one rename so a failed download never leaves a half-written app.
4. Create `/var/lib/live-rec-pi/logs` and write `/etc/live-rec-pi/config.toml` only if missing.
5. Install `live-rec-pi.service`, `systemctl daemon-reload`, `enable --now` (or `restart` on upgrade). The unit is enabled only after steps 2-4 succeed.
6. Print version, `systemctl is-active` result and config path.

The whole script body sits inside a function called on the last line, so a connection cut mid-download of the script runs nothing.
- Alternative: `git clone` on the board. Needs git installed and pulls history; a release tarball is smaller and maps cleanly to versions.
- Alternative: pip install from GitHub. Would need a compiler for `pyalsaaudio` on ARM (see Language).

## Risks / Trade-offs

- [Python too slow on a low-end board] → task 1 measures it before the writer is built; fall back to C for the capture/write path if it drops audio.
- [XR18 card name or sample format differ from assumptions] → task 1 records the real values; the default patterns are adjusted if needed.
- [Name patterns match a device that is not an XR18] → patterns are specific to the XR18 by default, and the session log records the matched card name and channel count, so a wrong match is visible.
- [FAT32/exFAT left dirty after a pull or power cut] → Linux still mounts them read-write; the writable probe catches the cases where it doesn't. Users may see a "scan and fix" prompt on Windows, but the data is intact up to the last flush.
- [`fsync` on cheap sticks can stall for seconds] → bounded queue of `buffer_seconds`; drops are logged rather than silent.
- [Wrong clock without RTC/network] → folder names may not match real time; the +1 s rule keeps them unique and the log records NTP sync state.
- [Running as root] → acceptable for a single-purpose appliance; the service only writes under `mount_root` and `local_log_dir`.
- [Piping a script from the internet into a root shell] → HTTPS only, the script lives in the project's own repo, versions are pinnable, and the function-wrapped body never runs a partial download.
- [`lsblk` output format changes] → only the JSON fields `name`, `tran`, `ro`, `mountpoints` and `children` are read, and `ro` is accepted both as a boolean (newer util-linux) and as "0"/"1" (older).
- [Lost tail on mixer removal] → audio in the last ALSA period may be lost; negligible.

## Open Questions

- Default `min_free_mb`: 1024 MB is ~6 min of 18-channel audio. Tune after first real use; it is only a config default.
