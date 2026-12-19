import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from live_rec_pi import config, leds, main, recorder


def make_led(root, name, trigger="none [heartbeat] timer", brightness="0", max_brightness="1"):
    path = os.path.join(root, name)
    os.makedirs(path)
    for attr, value in (("trigger", trigger), ("brightness", brightness), ("max_brightness", max_brightness)):
        with open(os.path.join(path, attr), "w") as f:
            f.write(value)
    return path


def read(root, name, attr):
    with open(os.path.join(root, name, attr)) as f:
        return f.read().strip()


class LedsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        make_led(self.root, "green:power", trigger="[none] timer", brightness="1")
        make_led(self.root, "red:status")
        self.leds = leds.Leds(config.Config(), self.root)

    def check(self, green, red):
        for name, expected in (("green:power", green), ("red:status", red)):
            if expected in ("blink", "fast"):
                self.assertEqual(read(self.root, name, "trigger"), "timer", name)
                self.assertEqual(read(self.root, name, "delay_on"), "500" if expected == "blink" else "250")
                self.assertEqual(read(self.root, name, "delay_off"), "500" if expected == "blink" else "250")
            else:
                self.assertEqual(read(self.root, name, "trigger"), "none", name)
                self.assertEqual(read(self.root, name, "brightness"), "1" if expected == "on" else "0", name)

    def test_idle_is_both_solid(self):
        self.leds.set(leds.IDLE)
        self.check("on", "on")

    def test_recording_blinks_green_and_turns_red_off(self):
        self.leds.set(leds.RECORDING)
        self.check("blink", "off")

    def test_error_blinks_red_fast_and_turns_green_off(self):
        self.leds.set(leds.ERROR)
        self.check("off", "fast")

    def test_idle_does_not_hide_an_error_but_recording_clears_it(self):
        self.leds.set(leds.ERROR)
        self.leds.set(leds.IDLE)
        self.check("off", "fast")
        self.leds.set(leds.RECORDING)
        self.check("blink", "off")
        self.leds.set(leds.IDLE)
        self.check("on", "on")

    def test_an_unusable_drive_shows_an_error_only_while_it_is_plugged_in(self):
        self.leds.set(leds.ERROR, latch=False)
        self.check("off", "fast")
        self.leds.set(leds.IDLE)  # drive unplugged
        self.check("on", "on")

    def test_a_drive_error_does_not_clear_a_failed_session(self):
        self.leds.set(leds.ERROR)
        self.leds.set(leds.ERROR, latch=False)
        self.leds.set(leds.IDLE)
        self.check("off", "fast")

    def test_names_blink_in_turn_red_half_a_period_after_green(self):
        writes = []
        real = leds.Led._write

        def spy(led, attr, value):
            writes.append((os.path.basename(led.path), attr, str(value), time.monotonic()))
            real(led, attr, value)

        with mock.patch.object(leds, "BLINK_MS", 100), mock.patch.object(leds.Led, "_write", spy):
            self.leds.set(leds.NAMED)
            self.assertEqual(read(self.root, "red:status", "brightness"), "0")  # red waits its turn
            time.sleep(0.4)
        self.assertEqual(read(self.root, "green:power", "trigger"), "timer")
        self.assertEqual(read(self.root, "red:status", "trigger"), "timer")
        self.assertEqual(read(self.root, "red:status", "delay_on"), "100")
        green = next(w for w in writes if w[:3] == ("green:power", "trigger", "timer"))
        red = next(w for w in writes if w[:3] == ("red:status", "trigger", "timer"))
        self.assertGreaterEqual(red[3] - green[3], 0.09)  # half a period later: they alternate
        self.assertLess(red[3] - green[3], 0.3)

    def test_green_starts_over_so_the_alternation_does_not_depend_on_when_it_began(self):
        self.leds.set(leds.RECORDING)  # green already blinking
        writes = []
        real = leds.Led._write
        spy = lambda led, attr, value: (writes.append((os.path.basename(led.path), attr, str(value))), real(led, attr, value))
        with mock.patch.object(leds, "BLINK_MS", 50), mock.patch.object(leds.Led, "_write", spy):
            self.leds.set(leds.NAMED)
            time.sleep(0.2)
        green = [w[1:] for w in writes if w[0] == "green:power"]
        # "none" first: writing "timer" while it already is "timer" would leave the blink running as it was
        self.assertEqual(green[:2], [("trigger", "none"), ("trigger", "timer")])
        self.assertEqual(read(self.root, "red:status", "trigger"), "timer")

    def test_leaving_names_before_red_starts_cancels_it(self):
        with mock.patch.object(leds, "BLINK_MS", 100):
            self.leds.set(leds.NAMED)
            self.leds.set(leds.IDLE)
            time.sleep(0.3)
        self.check("on", "on")

    def test_close_before_red_starts_cancels_it(self):
        with mock.patch.object(leds, "BLINK_MS", 100):
            self.leds.set(leds.NAMED)
            self.leds.close()
            time.sleep(0.3)
        self.assertEqual(read(self.root, "red:status", "trigger"), "heartbeat")  # as it was found

    def test_close_gives_the_leds_back_as_they_were(self):
        self.leds.set(leds.RECORDING)
        self.leds.close()
        self.assertEqual(read(self.root, "red:status", "trigger"), "heartbeat")
        self.assertEqual(read(self.root, "green:power", "trigger"), "none")
        self.assertEqual(read(self.root, "green:power", "brightness"), "1")

    def test_missing_leds_are_ignored(self):
        with self.assertLogs("live_rec_pi", "INFO"):
            nothing = leds.Leds(config.Config(), os.path.join(self.root, "nope"))
        nothing.set(leds.RECORDING)
        nothing.close()

    def test_empty_name_turns_a_led_off_from_use(self):
        only_red = leds.Leds(config.Config(led_green=""), self.root)
        only_red.set(leds.ERROR)
        self.assertEqual(read(self.root, "red:status", "trigger"), "timer")

    def test_a_failing_write_is_logged_once_and_never_raised(self):
        os.chmod(os.path.join(self.root, "red:status", "trigger"), 0o444)
        if os.access(os.path.join(self.root, "red:status", "trigger"), os.W_OK):
            self.skipTest("running as root: files cannot be made read-only")
        with self.assertLogs("live_rec_pi", "WARNING") as logged:
            self.leds.set(leds.ERROR)
            self.leds.set(leds.RECORDING)
            self.leds.set(leds.ERROR)
        self.assertEqual(len(logged.records), 1)


class MainLedsTest(unittest.TestCase):
    def record(self, run_session, indicator):
        with mock.patch.object(recorder, "run_session", run_session):
            return main.record(config.Config(network_timeout_s=0), "device", "XR18",
                               mock.Mock(channels=18), "drive", threading.Event(), indicator)

    def test_recording_is_shown_once_the_session_is_capturing(self):
        indicator = mock.Mock()
        states = []

        def run_session(*args, on_recording=None, **kw):
            states.append(list(indicator.set.call_args_list))  # nothing yet
            on_recording()
            return "audio device removed"

        self.assertEqual(self.record(run_session, indicator), "audio device removed")
        self.assertEqual(states, [[]])
        indicator.set.assert_called_once_with(leds.RECORDING)

    def test_names_are_shown_once_the_files_carry_them(self):
        indicator = mock.Mock()

        def run_session(*args, on_recording=None, on_names=None, **kw):
            on_recording()
            on_names()
            return "service stopped"

        self.record(run_session, indicator)
        self.assertEqual([c.args for c in indicator.set.call_args_list], [(leds.RECORDING,), (leds.NAMED,)])

    def test_a_plugged_in_but_unusable_drive_is_an_error_but_no_drive_is_not(self):
        match = (mock.Mock(card_id="XR18"), "XR18")
        params = mock.Mock(channels=18, rate=48000)
        with mock.patch.object(main.mixer, "list_capture_devices", return_value=[match[0]]), \
                mock.patch.object(main.mixer, "match_mixer", return_value=match), \
                mock.patch.object(main.mixer, "read_params", return_value=params):
            for reason, error in ((main.storage.NO_DRIVE, False), ("drive full", True)):
                with mock.patch.object(main.storage, "select_drive", return_value=(None, reason)):
                    ready, text, flagged = main.find_ready(config.Config())
                self.assertIsNone(ready)
                self.assertEqual(flagged, error, reason)

    def test_normal_ends_are_not_errors(self):
        self.assertIn("service stopped", main.NORMAL_ENDS)
        self.assertIn("audio device removed", main.NORMAL_ENDS)
        self.assertNotIn("drive full", main.NORMAL_ENDS)


if __name__ == "__main__":
    unittest.main()
