"""Service entry point: wait for a supported mixer and a USB drive, then record."""

import argparse
import logging
import signal
import threading

from live_rec_pi import __version__, config, leds, logs, mixer, recorder, storage, sysinfo, xair

log = logging.getLogger("live_rec_pi")
# Ways a session ends that are not a failure: the service was stopped, or the mixer was unplugged.
NORMAL_ENDS = ("service stopped", "audio device removed")


def find_ready(cfg):
    """((device, name, params, drive), None, False) when everything is ready, else (None, reason, error).

    error is True when a drive is plugged in but cannot be used (full, read-only, cannot be mounted).
    """
    devices = mixer.list_capture_devices()
    match = mixer.match_mixer(devices, cfg.supported_devices)
    if match is None:
        if not devices:
            return None, "no audio device found", False
        others = ", ".join(f'{d.card_id} "{d.card_name}"' for d in devices)
        return None, f"no supported mixer; unsupported audio devices: {others}", False

    device, name = match
    try:
        params = mixer.read_params(device)
    except mixer.UnusableDevice as e:
        return None, f"{name} found ({device.card_id}) but cannot be used: {e}", False

    drive, reason = storage.select_drive(cfg)
    if drive is None:  # name the mixer too, so live-rec-pi.log shows it was seen
        return (None, f"{name} found ({device.card_id}, {params.channels} ch, {params.rate} Hz), but {reason}",
                reason != storage.NO_DRIVE)
    return (device, name, params, drive), None, False


def record(cfg, device, name, params, drive, stop, indicator=None):
    """One session; returns why it ended. The mixer is looked for on the network for as long as it
    lasts, to name the files. indicator, when given, is told when recording starts and when the files
    are named."""
    finder = None
    if cfg.network_timeout_s > 0:
        finder = xair.ChannelNameFinder(cfg, name, params.channels)
        finder.start()
    extra = {"on_recording": lambda: indicator.set(leds.RECORDING),
             "on_names": lambda: indicator.set(leds.NAMED)} if indicator else {}
    try:
        return recorder.run_session(cfg, device, name, params, drive, stop,
                                    channel_names=finder.channel_names if finder else None, **extra)
    finally:
        if finder:
            finder.stop()  # the session is over, so the mixer is let go of on the network too


def main(argv=None):
    parser = argparse.ArgumentParser(prog="live-rec-pi", description=__doc__)
    parser.add_argument("--config", default=config.DEFAULT_PATH, help="config file (default: %(default)s)")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    cfg = config.load(args.config)
    logs.setup(cfg)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    log.info("live-rec-pi %s started", __version__)
    if cfg.stats_interval_s > 0:
        sysinfo.StatsReporter(cfg, stop).start()

    indicator = leds.Leds(cfg)
    indicator.set(leds.IDLE)
    last_reason = None
    try:
        while not stop.is_set():
            ready, reason, unusable_drive = find_ready(cfg)
            if ready is None:
                # a drive that is plugged in but unusable is an error; "error" also stays if the last session failed
                if unusable_drive:
                    indicator.set(leds.ERROR, latch=False)  # goes when the drive is unplugged
                else:
                    indicator.set(leds.IDLE)
                if reason != last_reason:  # log changes only, so live-rec-pi.log stays small
                    log.info("Not recording: %s", reason)
                    last_reason = reason
                stop.wait(cfg.poll_interval_s)
                continue
            last_reason = None
            ended = record(cfg, *ready, stop, indicator)
            indicator.set(leds.IDLE if ended in NORMAL_ENDS else leds.ERROR)
    except KeyboardInterrupt:
        pass
    except Exception:
        indicator.set(leds.ERROR)  # left on: systemd restarts the service in a few seconds
        raise
    indicator.close()
    log.info("live-rec-pi stopped")
    logs.shutdown()
    return 0
