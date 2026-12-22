"""HTTP sessions for loggers that keep closed TCP connections for several minutes."""

import socket
from collections import OrderedDict
from contextlib import ExitStack
from time import monotonic

import aiohttp

PORT_COOLDOWN = 180
# Keep the history through pairing, configuration reloads and session changes.
_recent: OrderedDict[int, float] = OrderedDict()


def _fresh_socket(addr_info):
    now = monotonic()
    while _recent and next(iter(_recent.values())) <= now:
        _recent.popitem(last=False)

    # Keep rejected ports bound until the OS has picked a different one.
    with ExitStack() as rejected:
        for _ in range(16):
            sock = socket.socket(*addr_info[:3])
            try:
                sock.bind(("0.0.0.0", 0))
                port = sock.getsockname()[1]
            except OSError:
                sock.close()
                raise
            if port not in _recent:
                _recent[port] = now + PORT_COOLDOWN
                return sock
            rejected.callback(sock.close)
    raise OSError("No fresh local port available for E-Linter")


def logger_session() -> aiohttp.ClientSession:
    """Scope the socket policy to Direct. The caller owns this session."""
    connector = aiohttp.TCPConnector(
        family=socket.AF_INET, socket_factory=_fresh_socket
    )
    return aiohttp.ClientSession(
        connector=connector, cookie_jar=aiohttp.DummyCookieJar()
    )
