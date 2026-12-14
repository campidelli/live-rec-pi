# Tasks

## 1. Hardware check on the board

- [ ] 1.1 With the XR18 connected, record the output of `cat /proc/asound/cards`, `arecord -l`, the capture PCM `info` file and `cat /proc/asound/cardN/stream0` in `docs/hardware.md`; verify the card ID and name match a default pattern (`XR18`, `X18`, `XAIR`, `X AIR`) and the `Capture:` section lists 18 channels
- [ ] 1.2 Run `arecord -D hw:<card> --dump-hw-params` and record supported sample formats, rates and channel count in `docs/hardware.md`; verify 18 channels and the native format are listed
- [ ] 1.3 Write a throwaway script that captures 18 ch with `python3-alsaaudio`, deinterleaves with numpy and writes to a USB stick for 10 minutes; verify zero overruns are reported. If it drops audio, stop and revisit the language decision in design.md
- [ ] 1.4 On the board, check whether `pip install pyalsaaudio` succeeds without a compiler and note the result in `docs/hardware.md`; verify the note confirms or overturns the apt-package decision in design.md

## 2. Project scaffold and configuration

- [x] 2.1 Create the `live_rec_pi` package and `live-rec-pi.service` (`Restart=always`); verify `python3 -m live_rec_pi --help` runs and a test asserts the package never imports `subprocess`
- [x] 2.2 Implement config loading from `/etc/live-rec-pi/config.toml` with built-in defaults for every key in design.md, the XR18 entry with its default name patterns (adjusted if task 1.1 shows they don't match); verify unit tests cover missing file, partial file and overridden values
- [x] 2.3 Document every config key and its default in `README.md`; verify each key in the defaults table appears there

## 3. Device detection and storage selection

- [x] 3.1 Implement supported-mixer detection from `/proc/asound/cards` and capture PCM `info` files, matching name patterns case-insensitively, first match wins; verify unit tests with fake `/proc/asound` trees for the XR18, `X18XR18` as card ID, a Behringer UMC (not matched), an unsupported interface and no interface
- [ ] 3.2 Implement parameter reading from the `Capture:` section of `stream0` (48 kHz preferred, else first rate; format order S32_LE, S24_3LE, S16_LE); verify unit tests using the `stream0` captured in task 1.1, one with only 44.1 kHz, and one with no supported format that is rejected with the offered formats logged
- [x] 3.3 Implement USB drive discovery from `/sys/block` (device path through `/usb`), partition and `ro` info from sysfs, and current mounts from `/proc/mounts`; verify unit tests with a fake sysfs tree containing `mmcblk0` and `sda1` select only `sda1`
- [ ] 3.4 Implement `mount(2)`/`umount2(MNT_DETACH)` via `ctypes` (trying `vfat`, `exfat`, `ext4`), stale-mount detach first, writable probe and free-space check against `min_free_mb`; verify on the board that a FAT32 and an exFAT stick both mount, and a read-only or below-minimum drive is rejected with the reason logged
- [ ] 3.5 Implement the WAITING loop polling every `poll_interval_s` and logging each reason to `waiting.log` (size-capped) and the journal; verify on the board that plugging the mixer and stick in after boot is detected within one interval

## 4. Recording session

- [x] 4.1 Implement session folder naming with the +1 s rule; verify unit tests for free name and two taken names
- [x] 4.2 Implement the WAV writer (24-bit PCM header, append, header patch + `fsync` on flush, S32_LE kept as top 24 bits, S24_3LE written as is, S16_LE written as 16-bit); verify a unit test that truncates a file after a flush and confirms the header length matches and the file parses
- [x] 4.3 Implement capture thread + bounded queue (`buffer_seconds`) + writer thread with drop/overrun counting; verify a unit test with a fake slow writer logs dropped length and loses nothing within the buffer
- [ ] 4.4 Wire RECORDING into the main loop writing `01-channel.wav`..`18-channel.wav`; verify on the board that a 5-minute session produces 18 playable files of the expected length

## 5. Logging

- [ ] 5.1 Implement session logging to `<session>/rec.log`, `<local_log_dir>/<session-name>.log` and the journal, `fsync`ed on the flush tick and at session end, with start details (mixer, drive, rate, channels, NTP sync state from `/run/systemd/timesync/synchronized`); verify a unit test that both files contain the same lines
- [ ] 5.2 Make a failing drive-side log handler drop out without stopping the other outputs; verify a unit test where the drive log raises EIO and the local log keeps receiving lines
- [ ] 5.3 Implement retention keeping the newest `keep_local_logs` session logs; verify a unit test with 101 files leaves 100

## 6. Session end and restart

- [ ] 6.1 Handle mixer removal: finalize headers, log reason, `fsync`, return to WAITING; verify on the board by unplugging the XR18 mid-session that files play and `rec.log` shows the reason
- [ ] 6.2 Handle drive loss on EIO/ENODEV/ENOSPC: log reason ("drive full" for ENOSPC), close handles, detach the mount, return to WAITING; verify a unit test per errno and, on the board, pulling the stick leaves the reason in the local log
- [ ] 6.3 Verify on the board that re-plugging the stick or mixer starts a new session in a new folder

## 7. Installer

- [ ] 7.1 Write `install.sh` with the pre-checks, apt deps, release download to a temp dir with atomic move into `/opt/live-rec-pi`, config-if-missing, log dir, unit install and `enable --now`, and the summary; body wrapped in a function called on the last line; verify `shellcheck install.sh` passes and every URL in it starts with `https://`
- [ ] 7.2 Support `LIVE_REC_PI_VERSION` (default: latest release); verify on the board that a pinned tag installs that version
- [ ] 7.3 Add a GitHub Actions workflow that builds the release tarball on tag push; verify a test tag produces a release with the tarball attached
- [ ] 7.4 Document the one-line install and upgrade commands in `README.md`; verify the documented command installs on a freshly flashed Armbian board, the service is active and enabled, and it is running again after a reboot
- [ ] 7.5 Verify re-running the install on an installed board upgrades the app and leaves `/etc/live-rec-pi/config.toml` and the local logs unchanged (compare checksums before and after)
- [ ] 7.6 Verify failure paths: running without `sudo` exits non-zero and changes nothing; blocking GitHub on a fresh board exits non-zero and `systemctl is-enabled live-rec-pi` reports not enabled

## 8. End-to-end checks on the board

- [ ] 8.1 Cut power mid-session, reboot, and verify every WAV of the cut session plays with at most ~10 s missing and both logs end within ~10 s of the cut
- [ ] 8.2 Fill a small stick until it is full during recording and verify the session ends with "drive full" and no new session starts until space is freed
- [ ] 8.3 Verify the local log directory contains only log files and no audio was written to the SD/eMMC (`find / -xdev -name '*.wav'` on the root filesystem returns nothing)

## Workflow follow-up

- Archive the change once the end-to-end checks pass.
