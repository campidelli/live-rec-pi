"""Mono PCM WAV files whose header is kept current on every flush, so a cut file stays valid."""

import os
import struct

import numpy as np

_HEADER = struct.Struct("<4sI4s4sIHHIIHH4sI")
HEADER_SIZE = _HEADER.size  # 44

# ALSA format -> bytes per sample in the capture stream
WIDTH = {"S32_LE": 4, "S24_3LE": 3, "S16_LE": 2}


def output_bits(fmt):
    return 16 if fmt == "S16_LE" else 24


def split_channels(raw, fmt, channels):
    """Interleaved capture bytes -> one bytes object per channel, little-endian PCM."""
    frames = np.frombuffer(raw, np.uint8).reshape(-1, channels, WIDTH[fmt])
    if fmt == "S32_LE":
        frames = frames[:, :, 1:]  # keep the top 24 bits
    return [frames[:, c, :].tobytes() for c in range(channels)]


class WavFile:
    def __init__(self, path, rate, bits):
        self.path, self.rate, self.bits = path, rate, bits
        self.data_bytes = 0
        self._f = open(path, "wb")
        self._f.write(self._header())

    def _header(self):
        align = self.bits // 8
        return _HEADER.pack(b"RIFF", 36 + self.data_bytes, b"WAVE", b"fmt ", 16, 1, 1,
                            self.rate, self.rate * align, align, self.bits, b"data", self.data_bytes)

    def write(self, data):
        self._f.write(data)
        self.data_bytes += len(data)

    def flush(self):
        """Make all audio written so far durable, with the header stating its length."""
        self._f.seek(0)
        self._f.write(self._header())
        self._f.seek(0, os.SEEK_END)
        self._f.flush()
        os.fsync(self._f.fileno())

    def rename(self, path):
        """Give the file another name; it stays open and keeps being written to."""
        os.rename(self.path, path)
        self.path = path

    def abandon(self):
        """Close without touching the drive again (it is gone); the last flush is what survives."""
        try:
            self._f.close()
        except OSError:
            pass

    def close(self):
        try:
            self.flush()
        finally:
            self._f.close()
