import os
import socket
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import adsb2gdl90 as m  # noqa: E402

ARP = """IP address       HW type     Flags       HW address            Mask     Device
10.42.0.51       0x1         0x2         02:00:00:00:00:01     *        wlan0
10.42.0.114      0x1         0x2         02:00:00:00:00:02     *        wlan0
10.42.0.77       0x1         0x0         00:00:00:00:00:00     *        wlan0
192.168.1.1      0x1         0x2         02:00:00:00:00:03     *        eth0
"""


class UnicastTest(unittest.TestCase):
    def make(self):
        out = m.UdpOut(4000, [], broadcast=False, client_subnet="10.42.0.0/24")
        out.ifaces = {"10.42.0.1": (socket.socket(socket.AF_INET, socket.SOCK_DGRAM), "10.42.0.255")}
        return out

    def test_parse_arp_skips_incomplete(self):
        self.assertEqual(m.parse_arp(ARP), [("10.42.0.51", "02:00:00:00:00:01"),
                                            ("10.42.0.114", "02:00:00:00:00:02"),
                                            ("192.168.1.1", "02:00:00:00:00:03")])

    def test_clients_only_in_subnet_and_sticky(self):
        out = self.make()
        out._update_clients(ARP, now=1000.0)
        self.assertEqual(sorted(out.clients), ["10.42.0.114", "10.42.0.51"])
        out._update_clients("IP address HW type Flags HW address Mask Device\n", now=1000.0 + 300)
        self.assertEqual(len(out.clients), 2)            # still remembered
        out._update_clients("IP address HW type Flags HW address Mask Device\n", now=1000.0 + 700)
        self.assertEqual(out.clients, {})                # expired

    def test_clients_kept_through_a_wifi_drop_of_any_length(self):
        out = self.make()
        out._update_clients(ARP, now=1.0)
        interface = out.ifaces
        out.ifaces = {}                                  # Wi-Fi down for 2 hours
        empty = "IP address HW type Flags HW address Mask Device\n"
        for minute in range(0, 121, 10):
            out._update_clients(empty, now=1.0 + minute * 60)
        self.assertEqual(sorted(out.clients), ["10.42.0.114", "10.42.0.51"])
        out.ifaces = interface                           # Wi-Fi back
        out._update_clients(empty, now=1.0 + 121 * 60)
        self.assertEqual(sorted(out.clients), ["10.42.0.114", "10.42.0.51"])   # at once
        out._update_clients(empty, now=1.0 + 121 * 60 + 700)
        self.assertEqual(out.clients, {})                # not seen for 10 min after the return

    def test_nothing_sent_to_a_client_whose_network_is_down(self):
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.2", 0))
        rx.settimeout(0.3)
        port = rx.getsockname()[1]
        out = m.UdpOut(port, [], broadcast=False, client_subnet="127.0.0.0/24")
        out.ifaces = {}
        out.clients = {"127.0.0.2": 0.0}
        out.send(b"\x7e\x00x\x7e")
        with self.assertRaises(socket.timeout):
            rx.recvfrom(10)

    def test_unicast_copy_reaches_client(self):
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.2", 0))
        rx.settimeout(2)
        port = rx.getsockname()[1]
        out = m.UdpOut(port, [], broadcast=False, client_subnet="127.0.0.0/8")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        out.ifaces = {"127.0.0.1": (s, "127.0.0.1")}
        out.clients = {"127.0.0.2": 0.0}
        out.send(b"\x7e\x00hello\x7e")
        self.assertEqual(rx.recvfrom(100)[0], b"\x7e\x00hello\x7e")

class MultiNetworkTest(unittest.TestCase):
    def test_two_subnets_and_clearing_per_network(self):
        out = m.UdpOut(4000, [], broadcast=False, client_subnet=["10.42.0.0/24", "172.20.10.0/28"])
        out.ifaces = {"10.42.0.1": (socket.socket(socket.AF_INET, socket.SOCK_DGRAM), "10.42.0.255"),
                      "172.20.10.2": (socket.socket(socket.AF_INET, socket.SOCK_DGRAM), "172.20.10.15")}
        arp = ARP + "172.20.10.3       0x1         0x2         aa:bb:cc:dd:ee:ff     *        wlan0\n"
        out._update_clients(arp, now=1.0)
        self.assertEqual(sorted(out.clients), ["10.42.0.114", "10.42.0.51", "172.20.10.3"])
        del out.ifaces["10.42.0.1"]                      # the own hotspot goes away
        out._update_clients("IP address HW type Flags HW address Mask Device\n", now=2.0)
        self.assertEqual(sorted(out.clients), ["10.42.0.114", "10.42.0.51", "172.20.10.3"])
        out._update_clients("IP address HW type Flags HW address Mask Device\n", now=700.0)
        self.assertEqual(sorted(out.clients), ["10.42.0.114", "10.42.0.51"])  # kept while down

    def test_small_subnet_is_probed_large_is_not(self):
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.2", 0))
        rx.settimeout(2)
        port = rx.getsockname()[1]
        out = m.UdpOut(port, [], broadcast=False, client_subnet="127.0.0.0/28")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        out.ifaces = {"127.0.0.1": (s, "127.0.0.15")}
        out._probe()
        self.assertEqual(rx.recvfrom(10)[0], b"")        # an empty probe reached the neighbour
        big = m.UdpOut(port, [], broadcast=False, client_subnet="127.0.0.0/8")
        big.ifaces = {"127.0.0.1": (s, "127.255.255.255")}
        rx.settimeout(0.3)
        big._probe()
        with self.assertRaises(socket.timeout):
            rx.recvfrom(10)                              # /8 is far too large to probe
        big._probe(include_large=True)
        with self.assertRaises(socket.timeout):
            rx.recvfrom(10)                              # also with the large probe

    def test_subnet_of_256_is_probed_only_with_the_large_probe(self):
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.2", 0))
        rx.settimeout(0.3)
        port = rx.getsockname()[1]
        out = m.UdpOut(port, [], broadcast=False, client_subnet="127.0.0.0/24")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        out.ifaces = {"127.0.0.1": (s, "127.0.0.255")}
        out._probe()
        with self.assertRaises(socket.timeout):
            rx.recvfrom(10)                              # not at each refresh
        out._probe(include_large=True)
        rx.settimeout(2)
        self.assertEqual(rx.recvfrom(10)[0], b"")        # but at the large probe


LEASES = """1795872000 02:00:00:00:00:04 10.42.0.23 iPad 01:02:00:00:00:00:04
1795872100 02:00:00:00:00:05 10.42.0.114 PC *
duid 00:01:00:01:00:00:aa:bb:cc:dd:ee:ff:00:11
"""


class DhcpLeaseTest(unittest.TestCase):
    def test_parse_dhcp_leases(self):
        self.assertEqual(m.parse_dhcp_leases(LEASES), ["10.42.0.23", "10.42.0.114"])
        self.assertEqual(m.parse_dhcp_leases(""), [])

    def test_lease_makes_a_client_without_arp(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".leases", delete=False) as fh:
            fh.write(LEASES)
        try:
            out = m.UdpOut(4000, [], broadcast=False, client_subnet="10.42.0.0/24",
                           dhcp_leases=fh.name)
            out.ifaces = {"10.42.0.1": (socket.socket(socket.AF_INET, socket.SOCK_DGRAM),
                                        "10.42.0.255")}
            empty = "IP address HW type Flags HW address Mask Device\n"
            out._update_clients(empty, now=1.0)
            self.assertEqual(sorted(out.clients), ["10.42.0.114", "10.42.0.23"])
            out._update_clients(empty, now=5000.0)       # the leases still exist: kept
            self.assertEqual(sorted(out.clients), ["10.42.0.114", "10.42.0.23"])
        finally:
            os.unlink(fh.name)

    def test_missing_lease_file_is_ignored(self):
        out = m.UdpOut(4000, [], broadcast=False, client_subnet="10.42.0.0/24",
                       dhcp_leases="/nonexistent/dhcp.leases")
        out.ifaces = {"10.42.0.1": (socket.socket(socket.AF_INET, socket.SOCK_DGRAM), "10.42.0.255")}
        out._update_clients(ARP, now=1.0)
        self.assertEqual(sorted(out.clients), ["10.42.0.114", "10.42.0.51"])


class UnicastOnlyTest(unittest.TestCase):
    """--no-broadcast with --unicast-subnet: each found device gets one unicast copy, no broadcast."""

    def test_no_broadcast_sends_only_to_clients(self):
        client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        client.bind(("127.0.0.2", 0))
        client.settimeout(2)
        port = client.getsockname()[1]
        broadcast_receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        broadcast_receiver.bind(("127.0.0.3", port))   # stands for the broadcast address
        broadcast_receiver.settimeout(0.3)
        out = m.UdpOut(port, [], broadcast=False, client_subnet="127.0.0.0/24")
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sender.bind(("127.0.0.1", 0))
        out.ifaces = {"127.0.0.1": (sender, "127.0.0.3")}
        out.clients = {"127.0.0.2": 0.0}
        out.send(b"\x7e\x00one\x7e")
        self.assertEqual(client.recvfrom(100)[0], b"\x7e\x00one\x7e")
        with self.assertRaises(socket.timeout):
            client.recvfrom(100)                         # exactly one copy
        with self.assertRaises(socket.timeout):
            broadcast_receiver.recvfrom(100)             # nothing to the broadcast address
        self.assertEqual(out.describe(), [])

    def test_with_broadcast_the_broadcast_address_still_gets_a_copy(self):
        broadcast_receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        broadcast_receiver.bind(("127.0.0.3", 0))
        broadcast_receiver.settimeout(2)
        port = broadcast_receiver.getsockname()[1]
        out = m.UdpOut(port, [], broadcast=True, client_subnet="127.0.0.0/24")
        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sender.bind(("127.0.0.1", 0))
        out.ifaces = {"127.0.0.1": (sender, "127.0.0.3")}
        out.send(b"\x7e\x00two\x7e")
        self.assertEqual(broadcast_receiver.recvfrom(100)[0], b"\x7e\x00two\x7e")

    def test_large_probe_once_per_minute(self):
        out = m.UdpOut(4000, [], broadcast=False, client_subnet="10.42.0.0/24")
        calls = []
        out._probe = lambda include_large=False: calls.append(include_large)
        out.ifaces = {}
        out.refresh_count = 0                            # as at start (the constructor refreshed)
        for _ in range(24):                              # 24 refreshes of 5 s = 2 min
            out._update_clients()
        self.assertEqual(calls.count(True), 2)
        self.assertEqual(calls[0], True)                 # at start, then every 12th refresh


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
