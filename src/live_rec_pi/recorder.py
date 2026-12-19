"""One recording session: capture thread -> bounded queue -> writer, with a durable flush."""

import datetime
import errno
import logging
import os
import queue
import re
import threading
import time

from live_rec_pi import logs, mixer, storage, sysinfo, wav

log = logging.getLogger("live_rec_pi")
PERIODS_PER_SECOND = 10  # 100 ms per ALSA read


def create_session_dir(root, now=None):
    """Make recording_YYYY-MM-DD-HHMMSS under root, adding a second while the name is taken."""
    stamp = (now or datetime.datetime.now()).replace(microsecond=0)
    while True:
        path = os.path.join(root, stamp.strftime("recording_%Y-%m-%d-%H%M%S"))
        try:
            os.mkdir(path)
            return path
        except FileExistsError:
            stamp += datetime.timedelta(seconds=1)


def channel_filename(number, name=""):
    """01-guitar.wav for channel 1 named "guitar"; 01-channel.wav without a name.

    The name is made safe for FAT and exFAT drives: other characters become "_".
    """
    safe = re.sub(r"[^\w+.-]+", "_", name.strip()).strip("._-")[:40]
    return f"{number:02d}-{safe or 'channel'}.wav"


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


def drive_loss_reason(error):
    if error.errno == errno.ENOSPC:
        return "drive full"
    if error.errno in (errno.EIO, errno.ENODEV):
        return f"drive removed ({os.strerror(error.errno)})"
    return f"drive write failed: {error.strerror or error}"


def _release(cfg, drive):
    """Detach our mount of a lost drive so it can be mounted again when it comes back."""
    if os.path.dirname(drive.mountpoint) == os.path.normpath(cfg.mount_root):
        storage.detach(drive.mountpoint)


def run_session(cfg, device, name, params, drive, stop, source_factory=AlsaSource, channel_names=None,
                on_recording=None, on_names=None):
    """Record until the mixer goes away, the drive is lost or stop is set. Returns why it ended.

    channel_names, when given, is called while recording and returns one name per channel as soon
    as they are known (else None); the files are then renamed to carry them.
    on_recording, when given, is called once audio is being captured, and on_names once the files
    carry the channel names (not when the mixer has none set).
    """
    try:
        folder = create_session_dir(drive.mountpoint)
        logs.start_session(cfg, folder)
    except OSError as e:
        reason = drive_loss_reason(e)
        log.error("session could not start: %s", reason)
        logs.end_session()
        _release(cfg, drive)
        return reason

    period = max(1, params.rate // PERIODS_PER_SECOND)
    bits = wav.output_bits(params.format)
    log.info("session %s: %s (%s) %d ch, %d Hz, %s -> %d-bit WAV, drive %s",
             os.path.basename(folder), name, device.card_name, params.channels, params.rate,
             params.format, bits, drive.partition.dev)
    log.info("drive %s mounted at %s; clock %s", drive.partition.dev, drive.mountpoint,
             "NTP-synchronised" if logs.ntp_synchronized() else "NOT synchronised (no network time yet)")
    try:
        sysinfo.report(cfg)  # the board's health when the drive was connected, in the drive log too
    except Exception as e:  # a health line must never stop a recording
        log.warning("could not read system stats: %s", e)

    files, capture, drive_error, reason, started = [], None, None, None, None
    try:
        names = [channel_filename(c + 1) for c in range(params.channels)]
        files = [wav.WavFile(os.path.join(folder, n), params.rate, bits) for n in names]
        try:
            source = source_factory(device, params, period)
        except Exception as e:  # busy or vanished between detection and opening
            reason = f"cannot open the audio device: {e}"
        else:
            q = queue.Queue(maxsize=max(1, int(cfg.buffer_seconds * PERIODS_PER_SECOND)))
            capture = Capture(source, q, params.rate, period)
            capture.start()
            started = time.monotonic()
            log.info("Recording started: %d channels to %s (%s ... %s)",
                     params.channels, folder, names[0], names[-1])
            if on_recording:
                on_recording()
            _write_loop(cfg, params, files, capture, q, stop, folder, channel_names, on_names)
    except OSError as e:  # a write or fsync to the drive failed
        drive_error = e
    finally:
        if capture:
            capture.stop()
            try:
                capture.source.close()
            except Exception:
                pass
        for f in files:
            try:
                f.abandon() if drive_error else f.close()  # close() finalizes headers and fsyncs
            except OSError as e:
                drive_error = drive_error or e
        if capture:
            _report_losses(capture, params.rate)

    if drive_error:
        reason = drive_loss_reason(drive_error)
    elif reason is None:
        if stop.is_set():
            reason = "service stopped"
        elif not mixer.card_present(device):
            reason = "audio device removed"
        else:
            reason = f"audio read error: {capture.error}"
    if started is not None:
        log.info("Recording stopped after %s; files are in %s",
                 str(datetime.timedelta(seconds=int(time.monotonic() - started))), folder)
    log.info("session ended: %s", reason)
    logs.end_session()
    if drive_error:
        _release(cfg, drive)
    return reason


def _name_files(folder, files, names):
    """Rename the files to carry the channel names; a failure is logged and recording goes on.

    Returns whether the files were renamed.
    """
    try:
        for number, (f, name) in enumerate(zip(files, names), 1):
            new = os.path.join(folder, channel_filename(number, name))
            if new != f.path:
                f.rename(new)
    except OSError as e:
        log.warning("could not rename the files to the channel names: %s", e.strerror or e)
        return False
    log.info("Files named after the mixer channels: %s", ", ".join(os.path.basename(f.path) for f in files))
    return True


def _write_loop(cfg, params, files, capture, q, stop, folder, channel_names, on_names=None):
    next_flush = time.monotonic() + cfg.flush_interval_s
    while not stop.is_set():
        if channel_names and (names := channel_names()):
            channel_names = None  # once: the names are kept for the rest of the session
            if _name_files(folder, files, names) and on_names and any(names):
                on_names()
        try:
            data = q.get(timeout=0.2)
        except queue.Empty:
            if not capture.is_alive():
                return  # capture ended and everything it queued is written
            data = None
        if data:
            for f, channel in zip(files, wav.split_channels(data, params.format, params.channels)):
                f.write(channel)
        if time.monotonic() >= next_flush:
            for f in files:
                f.flush()
            _report_losses(capture, params.rate)
            logs.sync()
            next_flush += cfg.flush_interval_s
