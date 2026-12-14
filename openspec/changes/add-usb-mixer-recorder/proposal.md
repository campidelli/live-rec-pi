# Proposal

## Why

Recording a gig or rehearsal from a USB digital mixer today needs a laptop and someone to start, watch and stop a DAW. A small headless ARM board (Raspberry Pi / Orange Pi running Armbian) that records every channel automatically on boot, survives power cuts and cable pulls, and never touches its own SD/eMMC with audio would make multitrack recording "plug in and forget".

## What Changes

- New headless recorder service that starts at boot and loops: wait for a supported USB mixer and a usable USB drive, record, and return to waiting when either goes away.
- Supported-device check by matching the audio device's ALSA card ID and name against a configurable list of name patterns (as the earlier prototype did); the Behringer XR18 is the first and only supported device in this change. Channel count, sample rate and format are read from the device before a session starts.
- Storage selection limited to USB-attached block devices; SD card and eMMC are never used for audio. A drive must be mounted, writable and above a configurable free-space minimum.
- Recording sessions in `rec_YYYYMMDDHHMMSS` folders on the USB drive (incrementing the seconds until the name is free), one WAV per channel named `NN-channel.wav` (`01-channel.wav` ... `18-channel.wav`).
- Power-loss resilience: every flush interval (default 10 s) the WAV headers are rewritten to the current length and audio plus logs are `fsync`ed, so a cut file is valid up to the last flush.
- Session end on mixer removal, drive removal or drive full (treated as removal); the service goes back to waiting and starts a new session when both are available again. Power cut needs no handling beyond the flush design.
- Logging: `rec.log` inside each session folder, a mirror `rec_YYYYMMDDHHMMSS.log` on the Pi's local storage (outside the RAM-backed `/var/log`), a size-capped `waiting.log` on the Pi for events outside sessions, and the system journal. Local session logs keep the newest N (default 100).
- All intervals, sizes, paths and limits are configurable.
- One-command installer: over SSH, `curl -fsSL <url> | sudo bash` fetches the script from the project's public GitHub repository, installs dependencies and the app, and registers it as a systemd service that starts at boot. Re-running it upgrades in place.
- The application uses Python libraries and kernel interfaces at runtime rather than external programs. The one exception is USB storage, which uses util-linux's `lsblk`, `mount` and `umount`.

## Capabilities

### New Capabilities
- `device-detection`: finding a connected USB audio interface and deciding whether it is a supported mixer.
- `storage-selection`: choosing a USB drive that is safe and fit to record to, and excluding SD/eMMC.
- `recording-session`: the session lifecycle — folder naming, per-channel WAV capture, periodic flush, and how sessions end and restart.
- `recording-logs`: session logs on the drive and on the Pi, the waiting log, flush and retention rules.
- `installation`: installing, upgrading and registering the recorder as a boot service with one command.

### Modified Capabilities
None (no existing specs).

## Impact

- Greenfield: no existing code. Adds the recorder application, its configuration file, a systemd unit and an install script.
- Target: ARM boards on Armbian with ALSA; needs permission to read audio devices and to mount USB storage.
- Runtime depends only on Python, its libraries, the kernel interfaces (`/sys`, `/proc`), util-linux (`lsblk`, `mount`, `umount`, always present on Armbian) and systemd. Installing needs root and internet access to GitHub.
- The repository must be public on GitHub so the install script can be fetched with a plain `curl`.
- Writes small log files to the board's SD/eMMC (`/var/lib/live-rec-pi/logs/` by default); audio is never written there.
- Unverified on hardware: the XR18's exact ALSA card ID, name and sample formats, and whether the chosen language keeps up with 18 channels on the target board. Both are early tasks.
