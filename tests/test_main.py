import threading
import unittest
from unittest import mock

from live_rec_pi import config, main, recorder, xair


class RecordTest(unittest.TestCase):
    def record(self, cfg, run_session):
        with mock.patch.object(recorder, "run_session", run_session):
            main.record(cfg, "device", "XR18", mock.Mock(channels=18), "drive", threading.Event())

    def test_the_network_lookup_lives_and_dies_with_the_session(self):
        seen = {}

        def run_session(*args, channel_names=None):
            seen["during"] = [t for t in threading.enumerate() if t.name == "channel-names"]
            seen["names"] = channel_names

        with mock.patch.object(xair.ChannelNameFinder, "_attempt", lambda self: (None, "no XR18 found on the network")), \
                self.assertLogs("live_rec_pi", "INFO"):
            self.record(config.Config(), run_session)
        self.assertEqual(len(seen["during"]), 1)  # looking while recording
        self.assertTrue(callable(seen["names"]))
        self.assertFalse(seen["during"][0].is_alive())  # and let go when the session ended

    def test_it_stops_even_when_the_session_fails(self):
        finders = []
        real_init = xair.ChannelNameFinder.__init__

        def keep(self, *a, **k):
            real_init(self, *a, **k)
            finders.append(self)

        def boom(*_, **__):
            raise RuntimeError("session crashed")

        with mock.patch.object(xair.ChannelNameFinder, "__init__", keep), \
                mock.patch.object(xair.ChannelNameFinder, "_attempt", lambda self: (None, "no XR18 found on the network")), \
                self.assertLogs("live_rec_pi", "INFO"), self.assertRaises(RuntimeError):
            self.record(config.Config(), boom)
        self.assertFalse(finders[0].is_alive())

    def test_zero_timeout_turns_the_network_off(self):
        seen = {}

        def run_session(*args, channel_names=None):
            seen["names"] = channel_names

        self.record(config.Config(network_timeout_s=0), run_session)
        self.assertIsNone(seen["names"])


if __name__ == "__main__":
    unittest.main()
