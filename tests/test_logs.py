import errno
import logging
import os
import tempfile
import time
import unittest

from live_rec_pi import config, logs

log = logging.getLogger("live_rec_pi")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


class SessionLogTest(unittest.TestCase):
    def setUp(self):
        self.local = tempfile.mkdtemp()
        self.folder = os.path.join(tempfile.mkdtemp(), "recording_2026-12-14-143802")
        os.mkdir(self.folder)
        self.cfg = config.Config(local_log_dir=self.local)
        log.setLevel(logging.INFO)
        self.addCleanup(logs.end_session)

    def test_both_files_get_the_same_lines(self):
        logs.start_session(self.cfg, self.folder)
        log.info("session started")
        log.warning("dropped 0.1 s")
        logs.sync()
        logs.end_session()
        mirror = os.path.join(self.local, "recording_2026-12-14-143802.log")
        self.assertEqual(read(os.path.join(self.folder, "live-rec-pi.log")), read(mirror))
        self.assertEqual(len(read(mirror)), 2)

    def test_failing_drive_log_does_not_stop_the_local_log(self):
        logs.start_session(self.cfg, self.folder)
        log.info("before")
        drive = next(h for h in logs._session if h.on_drive)

        def eio(*_):
            raise OSError(errno.EIO, "Input/output error")

        drive.stream.write = eio
        log.info("after drive pulled")
        log.info("still logging")
        logs.end_session()
        lines = read(os.path.join(self.local, "recording_2026-12-14-143802.log"))
        self.assertTrue(any("after drive pulled" in l for l in lines))
        self.assertTrue(any("still logging" in l for l in lines))
        self.assertTrue(any("drive log" in l and "stopped" in l for l in lines))
        self.assertTrue(drive.failed)


class MainLogCopyTest(unittest.TestCase):
    def setUp(self):
        self.local = tempfile.mkdtemp()
        self.folder = os.path.join(tempfile.mkdtemp(), "recording_2026-12-14-143802")
        os.mkdir(self.folder)
        self.cfg = config.Config(local_log_dir=self.local)
        logs.setup(self.cfg)  # the real handlers: live-rec-pi.log on the board
        self.addCleanup(logs.shutdown)
        self.addCleanup(logs.end_session)

    def test_the_copy_has_the_earlier_lines_and_follows_the_original(self):
        log.info("not recording: no drive")
        logs.start_session(self.cfg, self.folder)
        log.info("during the session")
        logs.end_session()
        log.info("after the session")
        host = read(os.path.join(self.local, "live-rec-pi.log"))
        drive = read(os.path.join(self.folder, "live-rec-pi.log"))
        self.assertEqual(drive, host[:-1])  # the same lines, up to the end of the session
        self.assertIn("not recording: no drive", drive[0])
        self.assertIn("during the session", drive[1])
        self.assertIn("after the session", host[-1])
        self.assertEqual(len(read(os.path.join(self.local, "recording_2026-12-14-143802.log"))), 1)

    def test_a_drive_that_cannot_take_the_copy_ends_the_start(self):
        with self.assertRaises(OSError):
            logs.start_session(self.cfg, os.path.join(self.folder, "gone", "recording_x"))
        self.assertEqual(logs._session, [])
        self.assertFalse(any(isinstance(h, logs.SessionFileHandler) for h in log.handlers))
        log.info("the main log still works")
        self.assertIn("still works", read(os.path.join(self.local, "live-rec-pi.log"))[-1])


class RetentionTest(unittest.TestCase):
    def test_101_files_leave_100(self):
        directory = tempfile.mkdtemp()
        now = time.time()
        for i in range(101):
            path = os.path.join(directory, f"recording_2026-12-14-00{i:04d}.log")
            open(path, "w").close()
            os.utime(path, (now - 1000 + i, now - 1000 + i))
        open(os.path.join(directory, "live-rec-pi.log"), "w").close()
        logs.prune_local_logs(directory, 100)
        remaining = sorted(os.listdir(directory))
        self.assertEqual(len(remaining), 101)  # 100 session logs + live-rec-pi.log
        self.assertNotIn("recording_2026-12-14-000000.log", remaining)  # the oldest went
        self.assertIn("live-rec-pi.log", remaining)


if __name__ == "__main__":
    unittest.main()
