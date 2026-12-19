# live-rec-pi

A headless multitrack recorder for an ARM board (Raspberry Pi, Orange Pi) running Armbian.
Plug a Behringer XR18 and a USB drive into the board. Every channel is recorded to its own
WAV file on the drive, starting at boot, with nothing to press.

## Install

On a freshly flashed Armbian board with internet access, over SSH:

```bash
curl -fsSL https://raw.githubusercontent.com/campidelli/live-rec-pi/main/install.sh | sudo bash
```

This installs the dependencies (`python3`, `python3-alsaaudio`, `python3-numpy`) and the latest
release into `/opt/live-rec-pi`, writes `/etc/live-rec-pi/config.toml` if it does not exist,
and enables the `live-rec-pi` service so it starts at boot.

**Upgrade:** run the same command again. The config file and the logs are kept.

**A specific release:**

```bash
curl -fsSL https://raw.githubusercontent.com/campidelli/live-rec-pi/main/install.sh | sudo LIVE_REC_PI_VERSION=v0.2.0 bash
```

**Start and stop:** from a clone on the board, `./start.sh` and `./stop.sh` start and stop the
installed service (they use `sudo` when not run as root). Stopping ends the session cleanly; the
service starts again at the next boot.

Releases are built by `.github/workflows/release.yml` when a `v*` tag is pushed.

## How it behaves

- At boot it waits until a supported mixer and a usable USB drive are both connected, then starts
  a session in `recording_YYYY-MM-DD-HHMMSS/` on the drive.
- Audio is never written to the SD card or eMMC.
- Unplugging the mixer or the drive, or the drive filling up, ends the session; plugging it back
  in starts a new one.

## Status LEDs

The board's two LEDs show what the recorder is doing (the names default to the Orange Pi Zero3's
`green:power` and `red:status`; see `led_green` and `led_red`):

| State | Green | Red |
|---|---|---|
| Running, not recording (no mixer or no drive) | solid | solid |
| Recording | blinking | off |
| Recording, and the files carry the mixer's channel names | blinking | blinking, in turn with green |
| Error | off | blinking fast |

The fourth state shows once the channel names have been read from the mixer on the network and the
files renamed, so it can appear a few seconds into a recording. It stays for the rest of the session,
even if the mixer then leaves the network, because the names are already in the file names. It is not
shown when the mixer has no names set, since the files are then still `NN-channel.wav`.

An error is either a session that ended badly (the drive filled up or was removed, or the audio could
not be read or opened), which stays on until the next recording starts, or a drive that is plugged in
but cannot be used (full, read-only, cannot be mounted), which shows while the mixer is connected and
goes when the drive is unplugged. No drive plugged in at all is not an error, and neither is
unplugging the mixer or stopping the service. When the service stops cleanly the LEDs go back to how they were
(power LED on, status LED heartbeat). A board without these LEDs is fine: they are just not used.

## Channel names from the network

If the mixer is also on the same network as the board (Ethernet or Wi-Fi), the recorder reads the
channel names from it and puts them in the file names: channel 1 named `Guitar` is recorded to
`01-Guitar.wav`. Channels without a name, and the two aux channels of the XR18's USB stream, stay
`NN-channel.wav`. Only the names are used, not colours or other settings.

- It looks for the mixer once a session has started, so recording never waits for the network. The
  files are renamed as soon as the names arrive, usually within a second or two. If the mixer is not
  found, it looks again every `network_interval_s` (10 seconds) for as long as the session lasts.
- The mixer is found by an OSC `/xinfo` broadcast on UDP port 10024 on every network the board is
  on, or asked directly when `mixer_ip` is set. If more than one XR18 answers, none is used and the
  log says so, because nothing tells which one is the USB-connected one: set `mixer_ip`.
- The names are read once and kept. After that, every `network_interval_s` it checks that the mixer still
  answers, and logs when it drops off the network and when it is back. While it is gone, and while
  the USB mixer is still plugged in, recording and the names carry on unchanged. When the USB mixer
  is unplugged the session ends, and the checks stop with it. Nothing stays open on the network,
  because it is UDP.
- Characters FAT and exFAT drives cannot hold are replaced by `_` in file names.

## Configuration

`/etc/live-rec-pi/config.toml`. Every key is optional; a missing file means all defaults.
`config.default.toml` in this repo lists them all.

| Key | Default | Meaning |
|---|---|---|
| `poll_interval_s` | `2` | Seconds between checks for the mixer and drive while waiting |
| `flush_interval_s` | `10` | Seconds between WAV header updates and `fsync` of audio and logs |
| `buffer_seconds` | `10` | Audio held in memory while the drive is slow to accept writes |
| `min_free_mb` | `1024` | A drive with less free space than this is treated as full |
| `local_log_dir` | `/var/lib/live-rec-pi/logs` | Logs on the board's own storage (not the RAM-backed `/var/log`) |
| `keep_local_logs` | `100` | Newest session logs kept in `local_log_dir` |
| `waiting_log_max_kb` | `1024` | Size cap of `live-rec-pi.log` |
| `stats_interval_s` | `900` | Seconds between system health lines in `live-rec-pi.log` (CPU, temperature, memory, free space); `0` turns them off |
| `network_timeout_s` | `3` | Seconds to wait for the mixer to answer on the network; `0` means never look for it there |
| `network_interval_s` | `10` | Seconds between looks at the network for the mixer, and then between checks that it is still there; at least `1` |
| `mixer_ip` | empty | The mixer's address on the network. Empty means find it by broadcast; set it when more than one mixer is on the network, or the broadcast does not reach it |
| `mount_root` | `/media/live-rec-pi` | USB drives are mounted under here |
| `led_green` | `green:power` | Name of the green LED under `/sys/class/leds`; empty means it is not used (see Status LEDs) |
| `led_red` | `red:status` | Name of the red LED under `/sys/class/leds`; empty means it is not used |
| `supported_devices` | XR18: `XR18`, `X18`, `XAIR`, `X AIR` | A capture device is the mixer when its ALSA card ID, card name or device name contains one of the patterns, ignoring case |

## Logs

- `live-rec-pi.log` in each session folder on the drive: a copy of the main log on the board (see
  below), taken when the session starts, so it begins with everything logged before the drive was
  usable (mixer and drive found, network names...), and then kept in step with it: every line is
  written to both. Start details (mixer, drive, rate, channels, whether the clock was
  NTP-synchronised), a `System:` health line from the moment the drive was connected and then every
  `stats_interval_s`, dropped audio, and why the session ended are all in it. The drive's copy is not
  size-capped or rotated.
- `recording_YYYY-MM-DD-HHMMSS.log` in `local_log_dir`: just the lines of that session, kept on the
  board in case the drive fails. The newest `keep_local_logs` are kept.
- `live-rec-pi.log` in `local_log_dir`: the main log, written all the time. It shows whether the
  recorder is recording or not and why, when a mixer and a drive are found, and for each session the
  channel count, the output folder and file names, how long it recorded and why it stopped.
  Every `stats_interval_s` (15 minutes by default) it also gets a `System:` line with CPU use, load,
  temperature, memory, uptime and free space on the board and the USB drive.
- The system journal: `journalctl -u live-rec-pi -f`.

## Development

Runs on Python 3.11+. The libraries are listed in `requirements.txt`: `numpy`, and `pyalsaaudio`
for capturing audio, which is Linux only.

### Set up from a clone

On Debian, Ubuntu or Armbian, install Python and the ALSA headers (needed to build `pyalsaaudio`),
then the libraries in a virtual environment:

```bash
sudo apt install python3 python3-venv python3-dev libasound2-dev
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

On macOS or Windows, skip the `apt` line. Only `numpy` is installed there, which is enough to run
the tests but not to record. To run the app itself, use the board or another Linux machine; USB
drives are handled with `lsblk`, `mount` and `umount`.

### Tests

The tests use only the standard library plus numpy:

```bash
PYTHONPATH=src python -m unittest discover -s tests
```

The code lives in `src/live_rec_pi/`. On Windows PowerShell, set `$env:PYTHONPATH = "src"` first.
