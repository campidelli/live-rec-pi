"""Logging: journal (stderr) and live-rec-pi.log on the board always; during a session also
a copy of live-rec-pi.log in the session folder on the drive, kept in step with the one on the
board, plus a mirror recording_YYYY-MM-DD-HHMMSS.log of the session's lines on the board."""

import glob
import logging
import logging.handlers
import os
import shutil
import sys

log = logging.getLogger("live_rec_pi")
FORMAT = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
MAIN_LOG = "live-rec-pi.log"  # on the board, and the copy of it in each session folder


def _fsync(stream):
    stream.flush()
    os.fsync(stream.fileno())


class SyncRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """Size-capped file that is fsynced after every line (lines are rare: only state changes)."""

    def emit(self, record):
        super().emit(record)
        if self.stream:
            try:
                _fsync(self.stream)
            except OSError:
                self.handleError(record)


_main = None


def setup(cfg):
    """Configure the logger once at startup."""
    global _main
    log.setLevel(logging.INFO)
    log.propagate = False
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))  # journald adds timestamps
    log.addHandler(console)

    os.makedirs(cfg.local_log_dir, exist_ok=True)
    _main = SyncRotatingFileHandler(
        os.path.join(cfg.local_log_dir, MAIN_LOG),
        maxBytes=cfg.waiting_log_max_kb * 1024, backupCount=1, encoding="utf-8")
    _main.setFormatter(FORMAT)
    log.addHandler(_main)


class SessionFileHandler(logging.FileHandler):
    """Session log file, fsynced on the flush tick. The one on the drive stops quietly when the drive fails."""

    def __init__(self, path, on_drive):
        super().__init__(path, encoding="utf-8")
        self.on_drive = on_drive
        self.failed = False

    def emit(self, record):
        if not self.failed:
            super().emit(record)

    def sync(self):
        if self.failed or not self.stream:
            return
        try:
            _fsync(self.stream)
        except OSError:
            self.handleError(None)

    def handleError(self, record):
        if not self.on_drive:
            return super().handleError(record)
        # Not removed from the logger here: that would skip the next handler for this record.
        self.failed = True
        log.warning("drive log %s stopped: write failed; logging continues on the board", self.baseFilename)

    def close(self):
        try:
            super().close()
        except OSError:
            pass  # the drive is gone; nothing more can be saved there


_session = []


def start_session(cfg, folder):
    """Copy live-rec-pi.log into the session folder, then write every line to the copy as well as to
    the original, and to <local_log_dir>/<folder name>.log, until end_session().

    Raises OSError when the drive cannot take the copy.
    """
    name = os.path.basename(folder)
    local = SessionFileHandler(os.path.join(cfg.local_log_dir, f"{name}.log"), on_drive=False)
    copy_path = os.path.join(folder, MAIN_LOG)
    # While the main log's lock is held no line is written to it, so the copy has every line up to
    # now and the copy's handler gets every line after.
    if _main:
        _main.acquire()
    try:
        if _main and os.path.exists(_main.baseFilename):
            shutil.copyfile(_main.baseFilename, copy_path)
        drive = SessionFileHandler(copy_path, on_drive=True)  # appends to the copy
        for handler in (local, drive):  # local first, so a failing drive handler is last in line
            handler.setFormatter(FORMAT)
            log.addHandler(handler)
            _session.append(handler)
    except OSError:
        local.close()
        raise
    finally:
        if _main:
            _main.release()
    prune_local_logs(cfg.local_log_dir, cfg.keep_local_logs)


def sync():
    """Make every session log line written so far durable."""
    for handler in _session:
        handler.sync()


def end_session():
    sync()
    while _session:
        handler = _session.pop()
        log.removeHandler(handler)
        handler.close()


def prune_local_logs(directory, keep):
    """Keep only the newest `keep` session logs (by modification time: the clock may have jumped)."""
    # rec_*.log is the older naming; those still age out
    files = sorted(glob.glob(os.path.join(directory, "recording_*.log"))
                   + glob.glob(os.path.join(directory, "rec_*.log")), key=os.path.getmtime)
    for path in files[:max(0, len(files) - keep)]:
        try:
            os.remove(path)
        except OSError as e:
            log.warning("could not delete old log %s: %s", path, e.strerror)


def ntp_synchronized():
    return os.path.exists("/run/systemd/timesync/synchronized")


def shutdown():
    global _main
    _main = None
    for handler in list(log.handlers):
        handler.close()
        log.removeHandler(handler)
