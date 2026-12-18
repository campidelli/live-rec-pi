"""Periodic health line in the log: CPU, load, temperature, memory, uptime and free disk space.

Everything comes from /proc and /sys, so no extra packages are needed. A value the board does
not offer (no temperature sensor, say) is left out of the line.
"""

import glob
import logging
import os
import shutil
import threading
import time

log = logging.getLogger("live_rec_pi")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def cpu_times(path="/proc/stat"):
    """(busy, total) CPU jiffies since boot, or None."""
    try:
        fields = [int(n) for n in _read(path).splitlines()[0].split()[1:9]]
    except (OSError, ValueError, IndexError):
        return None
    total = sum(fields)
    idle = fields[3] + fields[4]  # idle + iowait
    return total - idle, total


def cpu_percent(before, after):
    """CPU use between two cpu_times() samples, in percent."""
    total = after[1] - before[1]
    return 100 * (after[0] - before[0]) / total if total > 0 else 0.0


def memory_mb(path="/proc/meminfo"):
    """(used, total) in MB, where used excludes reclaimable cache, or None."""
    try:
        values = {}
        for line in _read(path).splitlines():
            key, _, rest = line.partition(":")
            values[key] = int(rest.split()[0])  # kB
        total, available = values["MemTotal"], values["MemAvailable"]
    except (OSError, ValueError, KeyError, IndexError):
        return None
    return (total - available) // 1024, total // 1024


def cpu_temp_c(root="/sys/class/thermal"):
    """Hottest thermal zone in degrees Celsius, or None."""
    temps = []
    for path in glob.glob(os.path.join(root, "thermal_zone*", "temp")):
        try:
            temps.append(int(_read(path)) / 1000)
        except (OSError, ValueError):
            pass
    return max(temps) if temps else None


def cpu_mhz(path="/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq"):
    try:
        return int(_read(path)) // 1000
    except (OSError, ValueError):
        return None


def uptime_s(path="/proc/uptime"):
    try:
        return int(float(_read(path).split()[0]))
    except (OSError, ValueError, IndexError):
        return None


def format_uptime(seconds):
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    return f"{days}d {hours}h {minutes}m" if days else f"{hours}h {minutes}m"


def free_gb(path):
    try:
        return shutil.disk_usage(path).free / 2**30
    except OSError:
        return None


def describe(cpu, cfg):
    """One line for the log. `cpu` is the CPU percentage, or None when there is no earlier sample."""
    parts = []
    if cpu is not None:
        parts.append(f"cpu {cpu:.0f}%")
    try:
        parts.append("load {:.2f} {:.2f} {:.2f}".format(*os.getloadavg()))
    except OSError:
        pass
    if (temp := cpu_temp_c()) is not None:
        parts.append(f"{temp:.1f} C")
    if (mhz := cpu_mhz()) is not None:
        parts.append(f"{mhz} MHz")
    if (mem := memory_mb()) is not None:
        parts.append(f"memory {mem[0]}/{mem[1]} MB used ({100 * mem[0] // mem[1]}%)")
    if (up := uptime_s()) is not None:
        parts.append(f"up {format_uptime(up)}")

    free = [("board", cfg.local_log_dir)]
    free += [(os.path.basename(p), p) for p in sorted(glob.glob(os.path.join(cfg.mount_root, "*")))
             if os.path.ismount(p)]
    space = [f"{name} {gb:.1f} GB" for name, path in free if (gb := free_gb(path)) is not None]
    if space:
        parts.append("free: " + ", ".join(space))
    return "System: " + ", ".join(parts)


_last = None  # (cpu_times, time) at the previous report
_lock = threading.Lock()


def prime():
    """Take the first CPU sample, so the next report has a CPU figure."""
    global _last
    with _lock:
        _last = (cpu_times(), time.monotonic())


def report(cfg):
    """Log the health line. Its CPU figure covers the time since the previous report, from any caller."""
    global _last
    with _lock:
        now, after = time.monotonic(), cpu_times()
        before, then = _last or (None, now)
        _last = (after, now)
    cpu = cpu_percent(before, after) if before and after and now - then >= 0.9 else None
    log.info("%s", describe(cpu, cfg))


class StatsReporter(threading.Thread):
    """Reports once at start and then every cfg.stats_interval_s until `stop` is set."""

    def __init__(self, cfg, stop):
        super().__init__(name="stats", daemon=True)
        self.cfg, self.stop = cfg, stop

    def run(self):
        prime()
        if self.stop.wait(1):  # a one second sample, so the line at startup has a CPU figure too
            return
        while True:
            try:
                report(self.cfg)
            except Exception as e:  # a health line must never take the recorder down
                log.warning("could not read system stats: %s", e)
            if self.stop.wait(self.cfg.stats_interval_s):
                return
