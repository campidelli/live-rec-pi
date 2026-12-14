"""Logging: journal (stderr) always, plus waiting.log on the board between sessions."""

import logging
import logging.handlers
import os
import sys

log = logging.getLogger("live_rec_pi")
FORMAT = logging.Formatter("%(asctime)s %(levelname)s %(message)s")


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


_waiting = None


def setup(cfg):
    """Configure the logger once at startup."""
    global _waiting
    log.setLevel(logging.INFO)
    log.propagate = False
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))  # journald adds timestamps
    log.addHandler(console)

    os.makedirs(cfg.local_log_dir, exist_ok=True)
    _waiting = SyncRotatingFileHandler(
        os.path.join(cfg.local_log_dir, "waiting.log"),
        maxBytes=cfg.waiting_log_max_kb * 1024, backupCount=1, encoding="utf-8")
    _waiting.setFormatter(FORMAT)
    log.addHandler(_waiting)


def shutdown():
    for handler in list(log.handlers):
        handler.close()
        log.removeHandler(handler)
