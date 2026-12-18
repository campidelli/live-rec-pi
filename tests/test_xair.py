import logging
import threading
import unittest
from unittest import mock

from fakes import FakeXAirMixer
from live_rec_pi import config, netif, xair

LOOPBACK = [netif.Interface("lo", "127.0.0.1", "127.0.0.1")]  # its "broadcast" is just the fake mixer


class XAirTest(unittest.TestCase):
    def mixer(self, names=(), **kwargs):
        fake = FakeXAirMixer(list(names) + [""] * 16, **kwargs)
        self.addCleanup(fake.close)
        return fake

    def test_discover_finds_the_mixer(self):
        fake = self.mixer()
        found = xair.discover("XR18", 0.6, port=fake.port, interfaces=LOOPBACK)
        self.assertEqual(found, [xair.NetworkMixer("127.0.0.1", "FOH", "XR18", "1.20")])

    def test_discover_ignores_other_models(self):
        fake = self.mixer(model="X32")
        self.assertEqual(xair.discover("XR18", 0.4, port=fake.port, interfaces=LOOPBACK), [])

    def test_discover_with_nothing_on_the_network(self):
        fake = self.mixer()
        port = fake.port
        fake.close()
        self.assertEqual(xair.discover("XR18", 0.3, port=port, interfaces=LOOPBACK), [])

    def test_probe_a_known_address(self):
        fake = self.mixer()
        self.assertEqual(xair.probe("127.0.0.1", "XR18", 0.6, port=fake.port).name, "FOH")
        self.assertIsNone(xair.probe("127.0.0.1", "X32", 0.3, port=fake.port))

    def test_read_channel_names(self):
        fake = self.mixer(["Kick", "", "Violão"])
        names = xair.read_channel_names("127.0.0.1", 4, 1, port=fake.port)
        self.assertEqual(names, ["Kick", "", "Violão", ""])

    def test_read_channel_names_when_the_mixer_is_silent(self):
        fake = self.mixer(["Kick"], answer_names=False)
        self.assertIsNone(xair.read_channel_names("127.0.0.1", 4, 0.6, port=fake.port))

    def test_cancel_stops_the_wait_at_once(self):
        fake = self.mixer(answer_names=False)
        cancel = threading.Event()
        cancel.set()
        self.assertIsNone(xair.read_channel_names("127.0.0.1", 4, 30, port=fake.port, cancel=cancel))


class FindMixerTest(unittest.TestCase):
    def test_two_mixers_are_not_guessed_between(self):
        mixers = [xair.NetworkMixer("10.0.0.5", "FOH", "XR18", "1"), xair.NetworkMixer("10.0.0.6", "Stage", "XR18", "1")]
        cfg = config.Config()
        with mock.patch.object(xair, "discover", lambda *a, **k: mixers):
            mixer, why = xair.find_mixer(cfg, "XR18", threading.Event())
        self.assertIsNone(mixer)
        self.assertIn("set mixer_ip", why)
        self.assertIn("10.0.0.6", why)

    def test_mixer_ip_skips_discovery(self):
        found = xair.NetworkMixer("10.0.0.5", "FOH", "XR18", "1")
        cfg = config.Config(mixer_ip="10.0.0.5")

        def no_discovery(*_, **__):
            raise AssertionError("discover must not run")

        with mock.patch.object(xair, "discover", no_discovery), \
                mock.patch.object(xair, "probe", lambda *a, **k: found):
            self.assertEqual(xair.find_mixer(cfg, "XR18", threading.Event()), (found, None))


class FinderTest(unittest.TestCase):
    def wait_for(self, condition, what):
        for _ in range(100):
            if condition():
                return
            threading.Event().wait(0.05)
        self.fail(f"timed out waiting for {what}")

    def test_finder_keeps_the_names_and_logs_when_the_mixer_goes_and_comes_back(self):
        fake = FakeXAirMixer(["Kick", "Snare"] + [""] * 14)
        cfg = config.Config(network_timeout_s=0.3, mixer_ip="127.0.0.1")
        port = fake.port
        real_probe, real_read = xair.probe, xair.read_channel_names
        finder = xair.ChannelNameFinder(cfg, "XR18", 18)
        with mock.patch.object(xair, "RETRY_S", 0.1), \
                mock.patch.object(xair, "probe", lambda *a, **k: real_probe(*a, **{**k, "port": port})), \
                mock.patch.object(xair, "read_channel_names", lambda *a, **k: real_read(*a, **{**k, "port": port})), \
                self.assertLogs("live_rec_pi", logging.INFO) as logs:
            self.assertIsNone(finder.channel_names())
            finder.start()
            self.wait_for(lambda: finder.channel_names() is not None, "the names")
            fake.close()  # the mixer drops off the network
            self.wait_for(lambda: any("no longer answers" in l for l in logs.output), "the loss to be logged")
            self.assertEqual(finder.channel_names()[:3], ["Kick", "Snare", ""])  # kept
            self.assertEqual(len(finder.channel_names()), 16)  # the two USB aux channels have no name here
            back = FakeXAirMixer(["Other"] * 16)  # and comes back, on another port in this test
            self.addCleanup(back.close)
            port = back.port
            self.wait_for(lambda: any("is back on the network" in l for l in logs.output), "the return to be logged")
            self.assertEqual(finder.channel_names()[0], "Kick")  # still the names read first
            finder.stop()
        self.assertFalse(finder.is_alive())
        text = "\n".join(logs.output)
        self.assertIn('found on the network at 127.0.0.1', text)
        self.assertIn("channel names: 1 Kick, 2 Snare", text)

    def test_finder_gives_up_when_stopped(self):
        cfg = config.Config(network_timeout_s=0.2, mixer_ip="127.0.0.1")
        finder = xair.ChannelNameFinder(cfg, "XR18", 18)
        with mock.patch.object(xair, "probe", lambda *a, **k: None), \
                self.assertLogs("live_rec_pi", logging.INFO) as logs:
            finder.start()
            finder.stop()
        self.assertFalse(finder.is_alive())
        self.assertIsNone(finder.channel_names())
        self.assertIn("recording goes on with default file names", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
