import socket
import struct
import unittest
from unittest import mock

from live_rec_pi import netif


def ifreq(*, flags=None, ip=None):
    """What the kernel returns: the 16-byte name, then the flags or a sockaddr_in."""
    if flags is not None:
        return b"eth0".ljust(16, b"\0") + struct.pack("H", flags) + b"\0" * 22
    return b"eth0".ljust(16, b"\0") + struct.pack("H", socket.AF_INET) + b"\0\0" + socket.inet_aton(ip) + b"\0" * 20


class ListInterfacesTest(unittest.TestCase):
    def list(self, interfaces):
        """interfaces: name -> (flags, ip, netmask), or None for one with no IPv4 address."""
        def fake_ioctl(sock, request, name):
            spec = interfaces[name]
            if spec is None and request != netif._SIOCGIFFLAGS:
                raise OSError("no address")
            flags, ip, netmask = spec or (netif._IFF_UP, None, None)
            return {netif._SIOCGIFFLAGS: lambda: ifreq(flags=flags),
                    netif._SIOCGIFADDR: lambda: ifreq(ip=ip),
                    netif._SIOCGIFNETMASK: lambda: ifreq(ip=netmask)}[request]()

        with mock.patch.object(netif, "_ioctl", fake_ioctl), \
                mock.patch.object(socket, "if_nameindex", lambda: list(enumerate(interfaces, 1))):
            return netif.list_interfaces()

    def test_up_interfaces_with_their_broadcast_address(self):
        up = netif._IFF_UP
        found = self.list({
            "lo": (up | netif._IFF_LOOPBACK, "127.0.0.1", "255.0.0.0"),
            "eth0": (up, "192.168.1.20", "255.255.255.0"),
            "wlan0": (up, "10.0.5.7", "255.255.0.0"),
            "eth1": (0, "192.168.9.1", "255.255.255.0"),  # down
            "usb0": None,  # no IPv4 address
            "tun0": (up, "10.9.9.2", "255.255.255.254"),  # /31: no broadcast address
        })
        self.assertEqual(found, [netif.Interface("eth0", "192.168.1.20", "192.168.1.255"),
                                 netif.Interface("wlan0", "10.0.5.7", "10.0.255.255")])

    def test_no_fcntl_means_nothing_listed(self):
        def no_fcntl(*_):
            raise ImportError("fcntl")

        with mock.patch.object(netif, "_ioctl", no_fcntl), \
                mock.patch.object(socket, "if_nameindex", lambda: [(1, "eth0")]):
            self.assertEqual(netif.list_interfaces(), [])


if __name__ == "__main__":
    unittest.main()
