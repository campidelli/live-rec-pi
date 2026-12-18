"""The board's two LEDs, used as a status display (Linux /sys/class/leds).

    idle       green solid,    red solid     app running, not recording (no mixer or no drive)
    recording  green blinking, red off
    error      green off,      red blinking  a session ended badly (drive full or lost, audio error)

"idle" never replaces a "latched" error (a session that failed): it stays until the next recording
starts. An error that is not latched (a drive that is plugged in but unusable) goes when the idle
state is set again, e.g. when the drive is unplugged. A board without
these LEDs, or a failed write, never affects recording: it is logged once and ignored.
"""

import logging
import os
import re
import threading

log = logging.getLogger("live_rec_pi")

IDLE, RECORDING, ERROR = "idle", "recording", "error"
# (green, red): "on", "off" or "blink"
PATTERNS = {IDLE: ("on", "on"), RECORDING: ("blink", "off"), ERROR: ("off", "blink")}
BLINK_MS = 500


class Led:
    """One LED under /sys/class/leds/<name>; missing or unwritable means it does nothing."""

    def __init__(self, root, name):
        self.path = os.path.join(root, name) if name else None
        self.present = bool(self.path) and os.path.isdir(self.path)
        self.mode = None
        self._saved = None
        self._warned = False
        if name and not self.present:
            log.info("LED %s not found in %s; it is not used", name, root)

    def _read(self, attr):
        with open(os.path.join(self.path, attr), encoding="ascii") as f:
            return f.read().strip()

    def _write(self, attr, value):
        with open(os.path.join(self.path, attr), "w", encoding="ascii") as f:
            f.write(str(value))

    def _try(self, action):
        if not self.present:
            return
        try:
            action()
        except OSError as e:
            self.mode = None  # unknown now: the next request writes again
            if not self._warned:
                self._warned = True
                log.warning("cannot control LED %s: %s", os.path.basename(self.path), e.strerror or e)

    def save(self):
        """Remember how the LED was set, to give it back at exit."""
        def action():
            active = re.search(r"\[([^\]]+)\]", self._read("trigger"))
            self._saved = (active.group(1) if active else "none", self._read("brightness"))
        self._try(action)

    def restore(self):
        def action():
            if self._saved:
                trigger, brightness = self._saved
                self._write("trigger", trigger)
                if trigger == "none":
                    self._write("brightness", brightness)
            self.mode = None
        self._try(action)

    def set(self, mode):
        if mode == self.mode:
            return

        def action():
            if mode == "blink":
                self._write("trigger", "timer")
                self._write("delay_on", BLINK_MS)  # these two files exist once the timer trigger is set
                self._write("delay_off", BLINK_MS)
            else:
                self._write("trigger", "none")
                self._write("brightness", self._read("max_brightness") if mode == "on" else 0)
            self.mode = mode
        self._try(action)


class Leds:
    def __init__(self, cfg, root="/sys/class/leds"):
        self.green = Led(root, cfg.led_green)
        self.red = Led(root, cfg.led_red)
        self.state = None
        self.latched = False
        self._lock = threading.Lock()
        self.green.save()
        self.red.save()

    def set(self, state, latch=True):
        """Show state. An ERROR set with latch=False is only shown while the caller keeps asking for it."""
        with self._lock:
            if state == IDLE and self.state == ERROR and self.latched:
                return  # a failed session stays on show until a recording starts again
            self.state = state
            self.latched = state == ERROR and (latch or self.latched)
            green, red = PATTERNS[state]
            self.green.set(green)
            self.red.set(red)

    def close(self):
        """Give the LEDs back as they were (power LED on, status LED heartbeat)."""
        with self._lock:
            self.state = None
            self.green.restore()
            self.red.restore()
