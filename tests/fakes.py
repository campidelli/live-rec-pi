"""Helpers that build fake /proc/asound and /sys/block trees in a temp dir."""

import os
import tempfile

# Stand-in for the XR18's stream0; replace with the real capture from task 1.1.
XR18_STREAM0 = """BEHRINGER X18/XR18 at usb-xhci-hcd.0.auto-1, high speed : USB Audio

Playback:
  Status: Stop
  Interface 1
    Altset 1
    Format: S32_LE
    Channels: 18
    Endpoint: 0x01 (1 OUT) (ASYNC)
    Rates: 44100, 48000
    Data packet interval: 125 us
    Bits: 24

Capture:
  Status: Stop
  Interface 2
    Altset 1
    Format: S32_LE
    Channels: 18
    Endpoint: 0x81 (1 IN) (ASYNC)
    Rates: 44100, 48000
    Data packet interval: 125 us
    Bits: 24
"""


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def proc_asound(cards):
    """cards: list of (number, card_id, card_name, device_name, stream0 text or None)."""
    root = tempfile.mkdtemp()
    lines = []
    for number, card_id, card_name, device_name, stream in cards:
        lines.append(f"{number:2d} [{card_id:<15}]: USB-Audio - {card_name}")
        lines.append(f"                      {card_name} at usb-xhci-hcd.0-1, high speed")
        card_dir = os.path.join(root, f"card{number}")
        write(os.path.join(card_dir, "pcm0c", "info"), f"card: {number}\ndevice: 0\nname: {device_name}\n")
        if stream is not None:
            write(os.path.join(card_dir, "stream0"), stream)
    write(os.path.join(root, "cards"), "\n".join(lines) + "\n")
    return root
