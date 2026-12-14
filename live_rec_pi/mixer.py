"""Find the supported mixer among ALSA capture devices and read its capture parameters.

Everything comes from /proc/asound, so no ALSA tools are needed and the
parameters can be read while another process holds the device.
"""

import dataclasses
import os
import re

PROC_ASOUND = "/proc/asound"

# " 1 [X18XR18        ]: USB-Audio - X18/XR18"
_CARD_LINE = re.compile(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s*\S+\s+-\s+(.*?)\s*$")
_PCM_CAPTURE_DIR = re.compile(r"^pcm(\d+)c$")

# ALSA format -> bytes per sample in the stream; preference order
FORMATS = (("S32_LE", 4), ("S24_3LE", 3), ("S16_LE", 2))
PREFERRED_RATE = 48000


@dataclasses.dataclass(frozen=True)
class CaptureDevice:
    card: int
    card_id: str
    card_name: str
    device: int
    device_name: str

    @property
    def label(self):
        return f"{self.card_id} {self.card_name} {self.device_name}"


@dataclasses.dataclass(frozen=True)
class CaptureParams:
    channels: int
    rate: int
    format: str


class UnusableDevice(Exception):
    """The mixer was found but cannot be captured from."""


def _read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def list_capture_devices(proc=PROC_ASOUND):
    """Every ALSA capture device, the same list `arecord -l` prints."""
    try:
        cards = _read(os.path.join(proc, "cards"))
    except FileNotFoundError:
        return []

    devices = []
    for line in cards.splitlines():
        m = _CARD_LINE.match(line)
        if not m:
            continue
        card, card_id, card_name = int(m.group(1)), m.group(2), m.group(3)
        card_dir = os.path.join(proc, f"card{card}")
        try:
            entries = sorted(os.listdir(card_dir))
        except FileNotFoundError:
            continue  # card vanished between reads
        for entry in entries:
            pcm = _PCM_CAPTURE_DIR.match(entry)
            if not pcm:
                continue
            device_name = ""
            try:
                for info_line in _read(os.path.join(card_dir, entry, "info")).splitlines():
                    if info_line.startswith("name:"):
                        device_name = info_line.split(":", 1)[1].strip()
                        break
            except FileNotFoundError:
                pass
            devices.append(CaptureDevice(card, card_id, card_name, int(pcm.group(1)), device_name))
    return devices


def match_mixer(devices, supported_devices):
    """First device whose label contains any pattern, ignoring case: (device, entry name) or None."""
    for device in devices:
        label = device.label.upper()
        for entry in supported_devices:
            if any(p.upper() in label for p in entry["patterns"]):
                return device, entry["name"]
    return None


def _parse_rates(text):
    """'44100, 48000' or '8000 - 96000 (continuous)' -> (list of rates, continuous range or None)."""
    numbers = [int(n) for n in re.findall(r"\d+", text)]
    if "continuous" in text and len(numbers) >= 2:
        return numbers[:1], (numbers[0], numbers[1])
    return numbers, None


def _capture_altsets(stream_text):
    """Parse the Capture: section of a USB-audio stream file into a list of altset dicts."""
    altsets, current, in_capture = [], None, False
    for line in stream_text.splitlines():
        if line and not line[0].isspace():
            in_capture = line.strip() == "Capture:"
            current = None
            continue
        if not in_capture:
            continue
        key, _, value = line.strip().partition(":")
        if key == "Format":
            current = {"formats": value.split(), "channels": None, "rates": [], "range": None}
            altsets.append(current)
        elif current is not None and key == "Channels":
            current["channels"] = int(value.strip())
        elif current is not None and key == "Rates":
            current["rates"], current["range"] = _parse_rates(value)
    return altsets


def read_params(device, proc=PROC_ASOUND):
    """Channels, rate and format to capture with. Raises UnusableDevice with the reason."""
    path = os.path.join(proc, f"card{device.card}", f"stream{device.device}")
    try:
        altsets = _capture_altsets(_read(path))
    except FileNotFoundError:
        raise UnusableDevice(f"cannot read {path}") from None

    offered = sorted({f for a in altsets for f in a["formats"]})
    for fmt, _ in FORMATS:
        for altset in altsets:
            if fmt not in altset["formats"]:
                continue
            if not altset["channels"]:
                raise UnusableDevice(f"channel count missing in {path}")
            low_high = altset["range"]
            if PREFERRED_RATE in altset["rates"] or (low_high and low_high[0] <= PREFERRED_RATE <= low_high[1]):
                rate = PREFERRED_RATE
            elif altset["rates"]:
                rate = altset["rates"][0]
            else:
                raise UnusableDevice(f"no sample rate listed in {path}")
            return CaptureParams(altset["channels"], rate, fmt)

    if not altsets:
        raise UnusableDevice(f"no capture stream in {path}")
    raise UnusableDevice(f"no supported sample format; device offers: {', '.join(offered) or 'none'}")


def card_present(device, proc=PROC_ASOUND):
    return os.path.isdir(os.path.join(proc, f"card{device.card}"))
