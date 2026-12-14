# live-rec-pi

A headless multitrack recorder for an ARM board (Raspberry Pi, Orange Pi) running Armbian.
Plug a Behringer XR18 and a USB drive into the board. Every channel is recorded to its own
WAV file on the drive, starting at boot, with nothing to press.

The plan this is built from lives in `openspec/changes/add-usb-mixer-recorder/`.

## How it behaves

- At boot it waits until a supported mixer and a usable USB drive are both connected, then starts
  a session in `rec_YYYYMMDDHHMMSS/` on the drive.
- Audio is never written to the SD card or eMMC.
- Unplugging the mixer or the drive, or the drive filling up, ends the session; plugging it back
  in starts a new one.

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
| `waiting_log_max_kb` | `1024` | Size cap of `waiting.log` |
| `mount_root` | `/media/live-rec-pi` | USB drives are mounted under here |
| `supported_devices` | XR18: `XR18`, `X18`, `XAIR`, `X AIR` | A capture device is the mixer when its ALSA card ID, card name or device name contains one of the patterns, ignoring case |

## Logs

- `rec.log` in each session folder on the drive: start details (mixer, drive, rate, channels,
  whether the clock was NTP-synchronised), dropped audio, and why the session ended.
- `rec_YYYYMMDDHHMMSS.log` in `local_log_dir`: the same lines, kept on the board in case the
  drive fails. The newest `keep_local_logs` are kept.
- `waiting.log` in `local_log_dir`: what the recorder is waiting for between sessions.
- The system journal: `journalctl -u live-rec-pi -f`.

## Development

Runs on Python 3.11+. Tests use only the standard library plus numpy:

```bash
python -m unittest discover -s tests
```
