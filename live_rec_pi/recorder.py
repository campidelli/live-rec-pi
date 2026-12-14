"""One recording session: capture thread -> bounded queue -> writer, with a durable flush."""

import datetime
import logging
import os
import queue
import threading
import time

from live_rec_pi import logs, mixer, wav

log = logging.getLogger("live_rec_pi")
PERIODS_PER_SECOND = 10  # 100 ms per ALSA read


def create_session_dir(root, now=None):
    """Make rec_YYYYMMDDHHMMSS under root, adding a second while the name is taken."""
    stamp = (now or datetime.datetime.now()).replace(microsecond=0)
    while True:
        path = os.path.join(root, stamp.strftime("rec_%Y%m%d%H%M%S"))
        try:
            os.mkdir(path)
            return path
        except FileExistsError:
            stamp += datetime.timedelta(seconds=1)


class AlsaSource:
    """Reads interleaved periods from the mixer's ALSA capture device."""

    def __init__(self, device, params, period_frames):
        import alsaaudio  # imported here so the rest of the package works without ALSA

        self._pcm = alsaaudio.PCM(
            alsaaudio.PCM_CAPTURE, alsaaudio.PCM_NORMAL,
            device=f"hw:{device.card},{device.device}", channels=params.channels, rate=params.rate,
            format=getattr(alsaaudio, f"PCM_FORMAT_{params.format}"), periodsize=period_frames)

    def read(self):
        """(frames, data); frames < 0 means an overrun."""
        return self._pcm.read()

    def close(self):
        self._pcm.close()


class Capture(threading.Thread):
    """Moves audio from the source into the queue; never touches the disk."""

    def __init__(self, source, q, rate, period_frames):
        super().__init__(name="capture", daemon=True)
        self.source, self.q, self.rate, self.period_frames = source, q, rate, period_frames
        self.stopping = threading.Event()
        self.error = None
        self.losses = []  # (wall time, frames, why); appended here, drained by the writer

    def run(self):
        last_read = time.monotonic()
        try:
            while not self.stopping.is_set():
                frames, data = self.source.read()
                now = time.monotonic()
                if frames < 0:
                    # shortcut: ALSA does not say how much an overrun lost; estimated from the gap
                    lost = max(0, int((now - last_read) * self.rate) - self.period_frames)
                    self.losses.append((datetime.datetime.now(), lost, "capture fell behind (estimated)"))
                elif frames:
                    try:
                        self.q.put_nowait(data)
                    except queue.Full:
                        self.losses.append((datetime.datetime.now(), frames, "buffer full"))
                last_read = now
        except Exception as e:  # device gone or other read error: ends the session
            self.error = e

    def stop(self):
        self.stopping.set()
        self.join(timeout=2)


def _report_losses(capture, rate):
    while capture.losses:
        when, frames, why = capture.losses.pop(0)
        log.warning("dropped %.3f s of audio at %s: %s", frames / rate, when.strftime("%H:%M:%S"), why)


def run_session(cfg, device, name, params, drive, stop, source_factory=AlsaSource):
    """Record until the mixer goes away or stop is set. Returns the reason the session ended."""
    folder = create_session_dir(drive.mountpoint)
    logs.start_session(cfg, folder)
    period = max(1, params.rate // PERIODS_PER_SECOND)
    bits = wav.output_bits(params.format)
    log.info("session %s: %s (%s) %d ch, %d Hz, %s -> %d-bit WAV, drive %s",
             os.path.basename(folder), name, device.card_name, params.channels, params.rate,
             params.format, bits, drive.partition.dev)
    log.info("drive %s mounted at %s; clock %s", drive.partition.dev, drive.mountpoint,
             "NTP-synchronised" if logs.ntp_synchronized() else "NOT synchronised (no network time yet)")

    files = [wav.WavFile(os.path.join(folder, f"{c + 1:02d}-channel.wav"), params.rate, bits)
             for c in range(params.channels)]
    q = queue.Queue(maxsize=max(1, int(cfg.buffer_seconds * PERIODS_PER_SECOND)))
    capture = Capture(source_factory(device, params, period), q, params.rate, period)
    capture.start()

    def flush():
        for f in files:
            f.flush()
        _report_losses(capture, params.rate)
        logs.sync()

    next_flush = time.monotonic() + cfg.flush_interval_s
    try:
        while not stop.is_set():
            try:
                data = q.get(timeout=0.2)
            except queue.Empty:
                if not capture.is_alive():
                    break  # capture ended and everything it queued is written
                data = None
            if data:
                for f, channel in zip(files, wav.split_channels(data, params.format, params.channels)):
                    f.write(channel)
            if time.monotonic() >= next_flush:
                flush()
                next_flush += cfg.flush_interval_s
    finally:
        capture.stop()
        try:
            capture.source.close()
        except Exception:
            pass
        for f in files:
            f.close()
        _report_losses(capture, params.rate)

    if stop.is_set():
        reason = "service stopped"
    elif not mixer.card_present(device):
        reason = "audio device removed"
    else:
        reason = f"audio read error: {capture.error}"
    log.info("session ended: %s", reason)
    logs.end_session()
    return reason
