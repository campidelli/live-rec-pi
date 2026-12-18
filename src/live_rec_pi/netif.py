"""The board's IPv4 networks, from the kernel, with no extra packages.

Used to broadcast on every network the board is on, not just the one the OS would pick.
"""

import dataclasses
import ipaddress
import socket
import struct

# Linux ioctl requests and interface flags (see netdevice(7))
_SIOCGIFFLAGS, _SIOCGIFADDR, _SIOCGIFNETMASK = 0x8913, 0x8915, 0x891B
_IFF_UP, _IFF_LOOPBACK = 0x1, 0x8


@dataclasses.dataclass(frozen=True)
class Interface:
    name: str
    ip: str
    broadcast: str


# Where there is nothing to list (not Linux, or no network up): the OS picks the way out.
ANY = Interface("any", "0.0.0.0", "255.255.255.255")


def _ioctl(sock, request, name):
    import fcntl  # imported here so the rest of the package works where there is no fcntl

    return fcntl.ioctl(sock.fileno(), request, struct.pack("256s", name.encode()[:15]))


def list_interfaces():
    """Every interface that is up, not loopback, and has an IPv4 address with a broadcast address."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            names = [name for _, name in socket.if_nameindex()]
        except OSError:
            return []
        for name in names:
            try:
                flags = struct.unpack_from("H", _ioctl(sock, _SIOCGIFFLAGS, name), 16)[0]
                if not flags & _IFF_UP or flags & _IFF_LOOPBACK:
                    continue
                ip = socket.inet_ntoa(_ioctl(sock, _SIOCGIFADDR, name)[20:24])
                netmask = socket.inet_ntoa(_ioctl(sock, _SIOCGIFNETMASK, name)[20:24])
                network = ipaddress.IPv4Network(f"{ip}/{netmask}", strict=False)
            except (OSError, ImportError, ValueError):
                continue  # no IPv4 address on it, or not a platform with these requests
            if network.prefixlen < 31:  # /31 and /32 have no broadcast address
                found.append(Interface(name, ip, str(network.broadcast_address)))
    return found
