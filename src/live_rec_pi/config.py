"""Configuration: built-in defaults, overridden by /etc/live-rec-pi/config.toml."""

import dataclasses
import tomllib

DEFAULT_PATH = "/etc/live-rec-pi/config.toml"


def _xr18():
    return [{"name": "XR18", "patterns": ["XR18", "X18", "XAIR", "X AIR"]}]


@dataclasses.dataclass(frozen=True)
class Config:
    poll_interval_s: float = 2
    flush_interval_s: float = 10
    buffer_seconds: float = 10
    min_free_mb: int = 1024
    local_log_dir: str = "/var/lib/live-rec-pi/logs"
    keep_local_logs: int = 100
    waiting_log_max_kb: int = 1024
    stats_interval_s: float = 900
    network_timeout_s: float = 3
    network_interval_s: float = 10
    mixer_ip: str = ""
    mount_root: str = "/media/live-rec-pi"
    led_green: str = "green:power"
    led_red: str = "red:status"
    supported_devices: list = dataclasses.field(default_factory=_xr18)


def load(path=DEFAULT_PATH):
    """Return the config; a missing file means all defaults."""
    try:
        with open(path, "rb") as f:
            values = tomllib.load(f)
    except FileNotFoundError:
        return Config()

    known = {f.name for f in dataclasses.fields(Config)}
    unknown = sorted(set(values) - known)
    if unknown:
        raise ValueError(f"{path}: unknown config keys: {', '.join(unknown)}")

    for entry in values.get("supported_devices", []):
        if not entry.get("name") or not entry.get("patterns"):
            raise ValueError(f"{path}: each supported_devices entry needs name and patterns")

    cfg = Config(**values)
    if cfg.network_interval_s < 1:
        raise ValueError(f"{path}: network_interval_s must be at least 1")
    return cfg
