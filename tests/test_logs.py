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
        self.assertEqual(read(os.path.join(self.folder, "rec.log")), read(mirror))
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
