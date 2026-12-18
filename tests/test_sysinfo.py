import os
import tempfile
import unittest
from unittest import mock

from live_rec_pi import config, sysinfo


def write(directory, name, text):
    path = os.path.join(directory, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


class ReadersTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_cpu_percent_between_two_samples(self):
        a = write(self.dir, "a", "cpu  100 0 100 700 100 0 0 0 0 0\n")  # busy 200, total 1000
        b = write(self.dir, "b", "cpu  200 0 200 1100 200 0 0 0 0 0\n")  # busy 400, total 1700
        self.assertAlmostEqual(sysinfo.cpu_percent(sysinfo.cpu_times(a), sysinfo.cpu_times(b)), 200 / 700 * 100)

    def test_memory_excludes_reclaimable_cache(self):
        path = write(self.dir, "meminfo", "MemTotal: 2097152 kB\nMemFree: 100 kB\nMemAvailable: 1048576 kB\n")
        self.assertEqual(sysinfo.memory_mb(path), (1024, 2048))

    def test_hottest_thermal_zone_wins(self):
        write(self.dir, "thermal_zone0/temp", "48500\n")
        write(self.dir, "thermal_zone1/temp", "52300\n")
        self.assertEqual(sysinfo.cpu_temp_c(self.dir), 52.3)

    def test_missing_sources_give_none(self):
        missing = os.path.join(self.dir, "nope")
        self.assertIsNone(sysinfo.cpu_times(missing))
        self.assertIsNone(sysinfo.memory_mb(missing))
        self.assertIsNone(sysinfo.cpu_temp_c(missing))
        self.assertIsNone(sysinfo.cpu_mhz(missing))
        self.assertIsNone(sysinfo.uptime_s(missing))

    def test_uptime_format(self):
        self.assertEqual(sysinfo.format_uptime(59 * 60), "0h 59m")
        self.assertEqual(sysinfo.format_uptime(2 * 86400 + 3 * 3600 + 120), "2d 3h 2m")


class DescribeTest(unittest.TestCase):
    def test_line_is_made_even_when_nothing_can_be_read(self):
        cfg = config.Config(local_log_dir=tempfile.mkdtemp(), mount_root=tempfile.mkdtemp())
        with mock.patch.object(sysinfo, "cpu_temp_c", return_value=None), \
                mock.patch.object(sysinfo, "cpu_mhz", return_value=None), \
                mock.patch.object(sysinfo, "memory_mb", return_value=None), \
                mock.patch.object(sysinfo, "uptime_s", return_value=None):
            line = sysinfo.describe(None, cfg)
        self.assertTrue(line.startswith("System: "))
        self.assertIn("free: board", line)
        self.assertNotIn("cpu ", line)

    def test_line_has_the_values(self):
        cfg = config.Config(local_log_dir=tempfile.mkdtemp(), mount_root=tempfile.mkdtemp())
        with mock.patch.object(sysinfo, "cpu_temp_c", return_value=52.34), \
                mock.patch.object(sysinfo, "memory_mb", return_value=(512, 2048)):
            line = sysinfo.describe(12.4, cfg)
        self.assertIn("cpu 12%", line)
        self.assertIn("52.3 C", line)
        self.assertIn("memory 512/2048 MB used (25%)", line)


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config.Config(local_log_dir=tempfile.mkdtemp(), mount_root=tempfile.mkdtemp())
        self.addCleanup(setattr, sysinfo, "_last", sysinfo._last)

    def test_cpu_figure_covers_the_time_since_the_previous_report(self):
        samples = iter([(100, 1000), (400, 1300)])  # busy, total: 300 of 300 jiffies busy
        clock = iter([10.0, 12.0])
        with mock.patch.object(sysinfo, "cpu_times", lambda: next(samples)), \
                mock.patch.object(sysinfo.time, "monotonic", lambda: next(clock)), \
                self.assertLogs("live_rec_pi", "INFO") as logs:
            sysinfo.prime()
            sysinfo.report(self.cfg)
        self.assertIn("cpu 100%", logs.output[0])

    def test_two_reports_at_once_leave_the_cpu_out(self):
        clock = iter([10.0, 10.1])
        with mock.patch.object(sysinfo, "cpu_times", lambda: (100, 1000)), \
                mock.patch.object(sysinfo.time, "monotonic", lambda: next(clock)), \
                self.assertLogs("live_rec_pi", "INFO") as logs:
            sysinfo.prime()
            sysinfo.report(self.cfg)
        self.assertNotIn("cpu ", logs.output[0])


if __name__ == "__main__":
    unittest.main()
