"""Find an X Air mixer (XR18 and its relatives) on the network and read its channel names.

All over UDP, port 10024, with OSC messages: a /xinfo broadcast finds the mixers, and one
request per channel (/ch/01/config/name ...) reads the names. Nothing is kept open between
requests, so there is no connection to close; ChannelNameFinder just stops asking.
"""

import dataclasses
import logging
import re
import select
import socket
import threading
import time

from live_rec_pi import netif, osc

log = logging.getLogger("live_rec_pi")

PORT = 10024
INPUT_CHANNELS = 16  # /ch/01 .. /ch/16; an XR18's USB stream adds two aux channels with no name here
RETRY_S = 10  # between looks at the network: for the mixer, then to see whether it is still there
_CHANNEL_NAME = re.compile(r"^/ch/(\d\d)/config/name$")


@dataclasses.dataclass(frozen=True)
class NetworkMixer:
    ip: str
    name: str
    model: str
    firmware: str


def _udp_socket(ip="0.0.0.0"):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind((ip, 0))
    except OSError:
        sock.close()
        raise
    return sock


def _replies(sockets, timeout, cancel):
    """(data, sender ip) of each datagram that arrives within `timeout`, until `cancel` is set."""
    deadline = time.monotonic() + timeout
    while not cancel.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        readable, _, _ = select.select(sockets, [], [], min(remaining, 0.2))  # short, to notice cancel
        for sock in readable:
            try:
                data, sender = sock.recvfrom(2048)
            except OSError:
                continue
            yield data, sender[0]


def _parse_xinfo(data, sender_ip, model):
    """The mixer a /xinfo reply describes, or None when it is not a reply from the wanted model."""
    try:
        address, args = osc.decode(data)
    except ValueError:
        return None
    if address != "/xinfo" or len(args) < 4 or model.upper() not in args[2].upper():
        return None
    return NetworkMixer(sender_ip, args[1], args[2], args[3])


def discover(model, timeout, port=PORT, interfaces=None, cancel=None):
    """Every mixer of `model` that answers a /xinfo broadcast on any of the board's networks."""
    cancel = cancel or threading.Event()
    if interfaces is None:
        interfaces = netif.list_interfaces()
    request = osc.encode("/xinfo")
    sockets, found = [], {}
    try:
        for interface in interfaces or [netif.ANY]:
            try:
                sock = _udp_socket(interface.ip)  # bound to the interface, so the broadcast leaves by it
            except OSError as e:
                log.debug("cannot use %s for discovery: %s", interface.name, e.strerror)
                continue
            sockets.append(sock)
            for target in {interface.broadcast, "255.255.255.255"}:
                try:
                    sock.sendto(request, (target, port))
                except OSError as e:
                    log.debug("broadcast on %s to %s failed: %s", interface.name, target, e.strerror)
        for data, ip in _replies(sockets, timeout, cancel) if sockets else ():
            mixer = _parse_xinfo(data, ip, model)
            if mixer:
                found[ip] = mixer
    finally:
        for sock in sockets:
            sock.close()
    return sorted(found.values(), key=lambda m: m.ip)


def probe(ip, model, timeout, port=PORT, cancel=None):
    """The mixer at a known address, or None when nothing there answers as `model`."""
    try:
        sock = _udp_socket()
    except OSError:
        return None
    try:
        sock.sendto(osc.encode("/xinfo"), (ip, port))
        for data, sender in _replies([sock], timeout, cancel or threading.Event()):
            mixer = _parse_xinfo(data, sender, model)
            if mixer:
                return mixer
    except OSError:
        pass  # unreachable or not an address
    finally:
        sock.close()
    return None


def read_channel_names(ip, count, timeout, port=PORT, cancel=None):
    """Names of channels 1..count ("" for one without a name), or None when the mixer never answered."""
    cancel = cancel or threading.Event()
    names = {}
    try:
        sock = _udp_socket()
    except OSError:
        return None
    try:
        end = time.monotonic() + timeout
        while len(names) < count and time.monotonic() < end and not cancel.is_set():
            for number in range(1, count + 1):  # asked again for the ones UDP lost
                if number not in names:
                    sock.sendto(osc.encode(f"/ch/{number:02d}/config/name"), (ip, port))
            for data, sender in _replies([sock], min(0.5, end - time.monotonic()), cancel):
                try:
                    address, args = osc.decode(data)
                except ValueError:
                    continue
                match = _CHANNEL_NAME.match(address)
                if sender == ip and match and args and 1 <= int(match.group(1)) <= count:
                    names[int(match.group(1))] = args[0].strip()
                if len(names) == count:
                    break
    except OSError:
        pass
    finally:
        sock.close()
    return [names.get(n, "") for n in range(1, count + 1)] if names else None


def find_mixer(cfg, model, cancel):
    """(mixer, None) for the mixer to use, else (None, why not)."""
    if cfg.mixer_ip:
        mixer = probe(cfg.mixer_ip, model, cfg.network_timeout_s, cancel=cancel)
        return (mixer, None) if mixer else (None, f"no {model} answered at {cfg.mixer_ip}")
    mixers = discover(model, cfg.network_timeout_s, cancel=cancel)
    if len(mixers) == 1:
        return mixers[0], None
    if not mixers:
        return None, f"no {model} found on the network"
    # Nothing ties a mixer on the network to the one on USB, so a guess could name the files wrongly.
    listing = ", ".join(f'"{m.name}" at {m.ip}' for m in mixers)
    return None, f"{len(mixers)} {model} mixers found on the network ({listing}); set mixer_ip to pick one"


class ChannelNameFinder(threading.Thread):
    """Looks at the network every RETRY_S seconds for as long as the session lasts.

    Until the mixer is found it reads its channel names. After that it only logs when the mixer
    drops off the network and when it comes back: the names it read are kept for the rest of the
    session, whatever happens to the network.

    Started with a session and stopped when it ends.
    """

    def __init__(self, cfg, model, channels):
        super().__init__(name="channel-names", daemon=True)
        self.cfg, self.model, self.channels = cfg, model, channels
        self._cancel = threading.Event()
        self._names = None
        self._mixer = None  # the mixer the names came from
        self._present = False  # whether it answered the last time it was asked

    def channel_names(self):
        """One name per channel ("" for none) once they have been read, else None."""
        return self._names

    def stop(self):
        self._cancel.set()
        self.join(timeout=2)

    def run(self):
        last_reason = None
        while not self._cancel.is_set():
            if self._names is None:
                names, reason = self._attempt()
                if names is not None:
                    self._names, self._present = names, True
                elif reason != last_reason:  # said once, not at every retry
                    log.info("Channel names not loaded: %s; recording goes on with default file names, "
                             "looking again every %d s", reason, RETRY_S)
                    last_reason = reason
            else:
                self._watch()
            self._cancel.wait(RETRY_S)

    def _watch(self):
        """Log when the mixer drops off the network and when it is back, possibly at another address."""
        if self._present:
            mixer = probe(self._mixer.ip, self.model, self.cfg.network_timeout_s, cancel=self._cancel)
        else:
            mixer = find_mixer(self.cfg, self.model, self._cancel)[0]
        if self._cancel.is_set() or bool(mixer) == self._present:
            return
        if mixer:
            log.info('%s "%s" is back on the network at %s', mixer.model, mixer.name, mixer.ip)
            self._mixer = mixer
        else:
            log.info('%s "%s" at %s no longer answers on the network; recording and the file names '
                     'carry on, looking again every %d s', self._mixer.model, self._mixer.name,
                     self._mixer.ip, RETRY_S)
        self._present = bool(mixer)

    def _attempt(self):
        mixer, reason = find_mixer(self.cfg, self.model, self._cancel)
        if mixer is None:
            return None, reason
        names = read_channel_names(mixer.ip, min(self.channels, INPUT_CHANNELS),
                                   self.cfg.network_timeout_s, cancel=self._cancel)
        if names is None:
            return None, f'{mixer.model} "{mixer.name}" at {mixer.ip} did not send its channel names'
        named = ", ".join(f"{n} {name}" for n, name in enumerate(names, 1) if name) or "none set on the mixer"
        log.info('%s "%s" found on the network at %s (firmware %s); channel names: %s',
                 mixer.model, mixer.name, mixer.ip, mixer.firmware, named)
        self._mixer = mixer
        return names, None
