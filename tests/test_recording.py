import datetime
import errno
import logging
import os
import struct
import tempfile
import threading
import unittest
import wave
from unittest import mock

from live_rec_pi import config, mixer, recorder, storage, wav


class SessionDirTest(unittest.TestCase):
    def test_free_name(self):
        root = tempfile.mkdtemp()
        path = recorder.create_session_dir(root, datetime.datetime(2026, 12, 14, 14, 38, 0, 500))
        self.assertEqual(os.path.basename(path), "recording_2026-12-14-143800")
        self.assertTrue(os.path.isdir(path))

    def test_two_taken_names(self):
        root = tempfile.mkdtemp()
        os.mkdir(os.path.join(root, "recording_2026-12-14-143800"))
        os.mkdir(os.path.join(root, "recording_2026-12-14-143801"))
        path = recorder.create_session_dir(root, datetime.datetime(2026, 12, 14, 14, 38, 0))
        self.assertEqual(os.path.basename(path), "recording_2026-12-14-143802")


class WavTest(unittest.TestCase):
    def test_header_matches_after_flush_and_cut(self):
        path = os.path.join(tempfile.mkdtemp(), "01-channel.wav")
        f = wav.WavFile(path, 48000, 24)
        f.write(b"\x01\x02\x03" * 1000)
        f.flush()
        flushed_size = os.path.getsize(path)
        f.write(b"\x04\x05\x06" * 500)  # not flushed: lost in a power cut
        f._f.flush()
        with open(path, "r+b") as raw:  # simulate the cut
            raw.truncate(flushed_size)
        with open(path, "rb") as raw:
            header = raw.read(wav.HEADER_SIZE)
        self.assertEqual(struct.unpack_from("<I", header, 40)[0], flushed_size - wav.HEADER_SIZE)
        self.assertEqual(struct.unpack_from("<I", header, 4)[0], flushed_size - 8)
        with wave.open(path) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()),
                             (1, 3, 48000, 1000))
        f._f.close()

    def test_close_finalizes(self):
        path = os.path.join(tempfile.mkdtemp(), "x.wav")
        f = wav.WavFile(path, 44100, 16)
        f.write(b"\x00\x01" * 10)
        f.close()
        with wave.open(path) as w:
            self.assertEqual((w.getsampwidth(), w.getnframes()), (2, 10))

    def test_split_s32_keeps_top_24_bits(self):
        frame = struct.pack("<ii", 0x11223344, 0x55667788)  # 2 channels, 1 frame
        self.assertEqual(wav.split_channels(frame, "S32_LE", 2), [b"\x33\x22\x11", b"\x77\x66\x55"])

    def test_split_s24_3le_and_s16(self):
        self.assertEqual(wav.split_channels(b"abcdef", "S24_3LE", 2), [b"abc", b"def"])
        self.assertEqual(wav.split_channels(b"abcd" * 2, "S16_LE", 2), [b"abab", b"cdcd"])
        self.assertEqual((wav.output_bits("S16_LE"), wav.output_bits("S32_LE")), (16, 24))


class FakeSource:
    """Yields `chunks` periods as fast as asked, then fails like an unplugged device."""

    def __init__(self, chunks, channels, period):
        self.chunks, self.channels, self.period = chunks, channels, period

    def read(self):
        if self.chunks:
            self.chunks -= 1
            return self.period, b"\x00\x00\x00\x01" * self.channels * self.period
        raise OSError("device gone")

    def close(self):
        pass


class SessionTest(unittest.TestCase):
    PARAMS = mixer.CaptureParams(channels=3, rate=1000, format="S32_LE")  # 100 frames per period
    DEVICE = mixer.CaptureDevice(9, "X18XR18", "X18/XR18", 0, "USB Audio")

    def run_session(self, chunks, slow_flush_s):
        drive = storage.Drive(storage.Partition("sda1", False), tempfile.mkdtemp())
        self.local = tempfile.mkdtemp()
        cfg = config.Config(buffer_seconds=1, flush_interval_s=0,  # queue of 10 periods, flush every loop
                            local_log_dir=self.local)
        real_flush = wav.WavFile.flush
        first = threading.Event()

        def slow(f):
            if not first.is_set():
                first.set()
                threading.Event().wait(slow_flush_s)  # drive stalls on the first flush
            real_flush(f)

        source = FakeSource(chunks, 3, 100)
        with mock.patch.object(wav.WavFile, "flush", slow), \
                self.assertLogs("live_rec_pi", "INFO") as logs:
            reason = recorder.run_session(cfg, self.DEVICE, "XR18", self.PARAMS, drive,
                                          threading.Event(), lambda *_: source)
        folder = os.path.join(drive.mountpoint, os.listdir(drive.mountpoint)[0])
        return reason, folder, "\n".join(logs.output)

    def frames(self, folder, n):
        with wave.open(os.path.join(folder, f"{n:02d}-channel.wav")) as w:
            return w.getnframes()

    def test_nothing_lost_within_buffer(self):
        reason, folder, output = self.run_session(chunks=8, slow_flush_s=0.3)
        self.assertEqual(sorted(os.listdir(folder)),
                         ["01-channel.wav", "02-channel.wav", "03-channel.wav", "rec.log"])
        with open(os.path.join(folder, "rec.log"), encoding="utf-8") as f:
            self.assertIn("session ended: audio device removed", f.read())
        self.assertEqual(os.listdir(self.local), [os.path.basename(folder) + ".log"])
        self.assertEqual(self.frames(folder, 1), 800)
        self.assertNotIn("dropped", output)
        self.assertEqual(reason, "audio device removed")  # card9 does not exist here

    def test_drops_logged_with_length(self):
        reason, folder, output = self.run_session(chunks=40, slow_flush_s=0.5)
        lost = 40 * 100 - self.frames(folder, 1)
        self.assertGreater(lost, 0)
        self.assertIn("dropped 0.100 s of audio", output)
        self.assertIn("buffer full", output)
        self.assertEqual(output.count("buffer full"), lost // 100)



class DriveLossTest(unittest.TestCase):
    PARAMS = SessionTest.PARAMS
    DEVICE = SessionTest.DEVICE

    def setUp(self):
        logger = logging.getLogger("live_rec_pi")  # INFO, as logs.setup() sets it in the service
        self.addCleanup(logger.setLevel, logger.level)
        logger.setLevel(logging.INFO)

    def lose_drive(self, err, after_writes=20):
        mount_root = tempfile.mkdtemp()
        mountpoint = os.path.join(mount_root, "sda1")
        os.mkdir(mountpoint)
        local = tempfile.mkdtemp()
        cfg = config.Config(local_log_dir=local, mount_root=mount_root, flush_interval_s=0)
        drive = storage.Drive(storage.Partition("sda1", False), mountpoint)
        real_write, calls = wav.WavFile.write, []

        def failing_write(f, data):
            calls.append(1)
            if len(calls) > after_writes:
                raise OSError(err, os.strerror(err))
            real_write(f, data)

        source = FakeSource(1000, 3, 100)
        with mock.patch.object(wav.WavFile, "write", failing_write), \
                mock.patch.object(storage, "detach") as detach:
            reason = recorder.run_session(cfg, self.DEVICE, "XR18", self.PARAMS, drive,
                                          threading.Event(), lambda *_: source)
        local_log = os.path.join(local, os.listdir(local)[0])
        with open(local_log, encoding="utf-8") as f:
            return reason, detach, f.read()

    def test_enospc_is_drive_full(self):
        reason, detach, local_log = self.lose_drive(errno.ENOSPC)
        self.assertEqual(reason, "drive full")
        self.assertIn("session ended: drive full", local_log)
        detach.assert_called_once()

    def test_eio_is_drive_removed(self):
        reason, detach, local_log = self.lose_drive(errno.EIO)
        self.assertTrue(reason.startswith("drive removed"))
        self.assertIn("session ended: drive removed", local_log)
        detach.assert_called_once()

    def test_enodev_is_drive_removed(self):
        reason, detach, _ = self.lose_drive(errno.ENODEV)
        self.assertTrue(reason.startswith("drive removed"))
        detach.assert_called_once()

    def test_mount_outside_mount_root_is_left_alone(self):
        drive = storage.Drive(storage.Partition("sda1", False), "/media/someone/stick")
        with mock.patch.object(storage, "detach") as detach:
            recorder._release(config.Config(), drive)
        detach.assert_not_called()

    def test_session_cannot_start_on_dead_drive(self):
        drive = storage.Drive(storage.Partition("sda1", False), os.path.join(tempfile.mkdtemp(), "gone"))
        with mock.patch.object(storage, "detach"):
            reason = recorder.run_session(config.Config(local_log_dir=tempfile.mkdtemp()), self.DEVICE,
                                          "XR18", self.PARAMS, drive, threading.Event(), None)
        self.assertTrue(reason.startswith("drive write failed") or reason.startswith("drive removed"))


if __name__ == "__main__":
    unittest.main()
