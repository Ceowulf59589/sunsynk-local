"""Exercise local port selection without a physical logger."""

import socket
import unittest
from collections import OrderedDict
from unittest.mock import MagicMock, patch

from custom_components.sunsynk_local.driver import transport

INFO = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("192.0.2.1", 80))


def candidate(port):
    sock = MagicMock()
    sock.getsockname.return_value = ("0.0.0.0", port)
    return sock


class Ports(unittest.TestCase):
    def setUp(self):
        self.recent = OrderedDict()
        self.enterContext(patch.object(transport, "_recent", self.recent))

    def test_recent_port_rejected_until_expiry(self):
        first, duplicate, fresh, expired = [
            candidate(p) for p in (49000, 49000, 49001, 49000)
        ]
        with (
            patch.object(
                transport.socket,
                "socket",
                side_effect=[first, duplicate, fresh, expired],
            ),
            patch.object(transport, "monotonic", side_effect=[0, 179, 180]),
        ):
            self.assertIs(transport._fresh_socket(INFO), first)
            first.close()
            self.assertIs(transport._fresh_socket(INFO), fresh)
            duplicate.close.assert_called_once()
            fresh.close.assert_not_called()
            self.assertIs(transport._fresh_socket(INFO), expired)
            expired.bind.assert_called_once_with(("0.0.0.0", 0))

    def test_exhaustion_closes_all_rejected_sockets(self):
        self.recent[49000] = float("inf")
        sockets = [candidate(49000) for _ in range(16)]
        with (
            patch.object(transport.socket, "socket", side_effect=sockets),
            self.assertRaises(OSError),
        ):
            transport._fresh_socket(INFO)
        for sock in sockets:
            sock.close.assert_called_once()

    def test_bind_failure_closes_socket(self):
        sock = candidate(49000)
        sock.bind.side_effect = OSError("No free ports")
        with (
            patch.object(transport.socket, "socket", return_value=sock),
            self.assertRaises(OSError),
        ):
            transport._fresh_socket(INFO)
        sock.close.assert_called_once()
        self.assertFalse(self.recent)
