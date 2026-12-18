"""Helpers that build fake /proc/asound trees in a temp dir."""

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


class FakeXAirMixer:
    """A UDP server on loopback that answers like an X Air mixer: /xinfo and /ch/NN/config/name."""

    def __init__(self, names, model="XR18", name="FOH", answer_names=True):
        import socket
        import threading

        self.names, self.model, self.name, self.answer_names = names, model, name, answer_names
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self.requests = []
        self._running = True
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        import re
        import socket

        from live_rec_pi import osc

        while self._running:
            try:
                data, sender = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            address, _ = osc.decode(data)
            self.requests.append(address)
            if address == "/xinfo":
                reply = osc.encode("/xinfo", "127.0.0.1", self.name, self.model, "1.20")
            elif self.answer_names and (m := re.match(r"^/ch/(\d\d)/config/name$", address)):
                reply = osc.encode(address, self.names[int(m.group(1)) - 1])
            else:
                continue
            self.sock.sendto(reply, sender)

    def close(self):
        self._running = False
        self._thread.join()
        self.sock.close()
