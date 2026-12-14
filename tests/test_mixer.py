import os
import unittest

from live_rec_pi import config, mixer
from fakes import XR18_STREAM0, proc_asound, write

SUPPORTED = config.Config().supported_devices


def stream(capture_lines):
    return "Device : USB Audio\n\nCapture:\n  Status: Stop\n  Interface 2\n    Altset 1\n" + capture_lines


class DetectTest(unittest.TestCase):
    def detect(self, cards):
        proc = proc_asound(cards)
        return mixer.match_mixer(mixer.list_capture_devices(proc), SUPPORTED), proc

    def test_xr18_found(self):
        match, _ = self.detect([(1, "X18XR18", "X18/XR18", "USB Audio", XR18_STREAM0)])
        self.assertEqual(match[1], "XR18")
        self.assertEqual(match[0].card, 1)

    def test_card_id_and_case_ignored(self):
        match, _ = self.detect([(0, "x18xr18", "Mixer", "USB Audio", None)])
        self.assertIsNotNone(match)
        match, _ = self.detect([(0, "Card", "Behringer x air", "USB Audio", None)])
        self.assertIsNotNone(match)

    def test_other_behringer_not_matched(self):
        match, proc = self.detect([(1, "U192k", "UMC204HD 192k", "USB Audio", None)])
        self.assertIsNone(match)
        self.assertEqual(len(mixer.list_capture_devices(proc)), 1)

    def test_unsupported_interface(self):
        match, _ = self.detect([(0, "Device", "USB Audio Device", "USB Audio", None)])
        self.assertIsNone(match)

    def test_no_interface(self):
        proc = proc_asound([])
        self.assertEqual(mixer.list_capture_devices(proc), [])
        self.assertEqual(mixer.list_capture_devices(os.path.join(proc, "missing")), [])

    def test_first_match_wins(self):
        match, _ = self.detect([(0, "Other", "Other", "USB Audio", None),
                                (1, "XR18a", "XR18", "USB Audio", None),
                                (2, "XR18b", "XR18", "USB Audio", None)])
        self.assertEqual(match[0].card_id, "XR18a")

    def test_playback_only_card_is_not_a_candidate(self):
        proc = proc_asound([])
        write(os.path.join(proc, "cards"), " 0 [XR18           ]: USB-Audio - XR18\n")
        write(os.path.join(proc, "card0", "pcm0p", "info"), "name: USB Audio\n")
        self.assertEqual(mixer.list_capture_devices(proc), [])


class ParamsTest(unittest.TestCase):
    def params(self, stream_text):
        proc = proc_asound([(1, "X18XR18", "X18/XR18", "USB Audio", stream_text)])
        device = mixer.list_capture_devices(proc)[0]
        return mixer.read_params(device, proc)

    def test_xr18(self):
        self.assertEqual(self.params(XR18_STREAM0), mixer.CaptureParams(18, 48000, "S32_LE"))

    def test_only_44k1(self):
        p = self.params(stream("    Format: S32_LE\n    Channels: 18\n    Rates: 44100\n"))
        self.assertEqual(p.rate, 44100)

    def test_continuous_range_includes_48k(self):
        p = self.params(stream("    Format: S24_3LE\n    Channels: 2\n    Rates: 8000 - 96000 (continuous)\n"))
        self.assertEqual((p.rate, p.format), (48000, "S24_3LE"))

    def test_format_preference(self):
        p = self.params(stream("    Format: S16_LE\n    Channels: 2\n    Rates: 48000\n"
                               "    Altset 2\n    Format: S24_3LE\n    Channels: 2\n    Rates: 48000\n"))
        self.assertEqual(p.format, "S24_3LE")

    def test_no_supported_format(self):
        with self.assertRaisesRegex(mixer.UnusableDevice, "offers: FLOAT_LE"):
            self.params(stream("    Format: FLOAT_LE\n    Channels: 18\n    Rates: 48000\n"))

    def test_missing_channel_count(self):
        with self.assertRaisesRegex(mixer.UnusableDevice, "channel count"):
            self.params(stream("    Format: S32_LE\n    Rates: 48000\n"))

    def test_playback_section_ignored(self):
        with self.assertRaisesRegex(mixer.UnusableDevice, "no capture stream"):
            self.params("Device\n\nPlayback:\n  Interface 1\n    Format: S32_LE\n    Channels: 18\n    Rates: 48000\n")

    def test_missing_stream_file(self):
        with self.assertRaises(mixer.UnusableDevice):
            self.params(None)


if __name__ == "__main__":
    unittest.main()
