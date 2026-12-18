import os
import tempfile
import unittest

from live_rec_pi import config


class ConfigTest(unittest.TestCase):
    def write(self, text):
        fd, path = tempfile.mkstemp(suffix=".toml")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        self.addCleanup(os.remove, path)
        return path

    def test_missing_file_gives_defaults(self):
        cfg = config.load("/nonexistent/config.toml")
        self.assertEqual(cfg, config.Config())
        self.assertEqual(cfg.flush_interval_s, 10)
        self.assertEqual(cfg.supported_devices[0]["patterns"], ["XR18", "X18", "XAIR", "X AIR"])

    def test_partial_file_keeps_other_defaults(self):
        cfg = config.load(self.write("flush_interval_s = 5\n"))
        self.assertEqual(cfg.flush_interval_s, 5)
        self.assertEqual(cfg.poll_interval_s, 2)
        self.assertEqual(cfg.keep_local_logs, 100)

    def test_overridden_values(self):
        cfg = config.load(self.write(
            'min_free_mb = 50\nmount_root = "/mnt/x"\n'
            '[[supported_devices]]\nname = "X32"\npatterns = ["X32"]\n'))
        self.assertEqual(cfg.min_free_mb, 50)
        self.assertEqual(cfg.mount_root, "/mnt/x")
        self.assertEqual(cfg.supported_devices, [{"name": "X32", "patterns": ["X32"]}])

    def test_unknown_key_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "flush_interval"):
            config.load(self.write("flush_interval = 5\n"))

    def test_network_interval_cannot_be_a_busy_loop(self):
        with self.assertRaisesRegex(ValueError, "network_interval_s"):
            config.load(self.write("network_interval_s = 0\n"))

    def test_device_entry_needs_patterns(self):
        with self.assertRaises(ValueError):
            config.load(self.write('[[supported_devices]]\nname = "X32"\n'))


if __name__ == "__main__":
    unittest.main()
