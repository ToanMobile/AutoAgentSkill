"""Filtering HTTP CONNECT proxy for sandboxed reviewer calls."""
from __future__ import annotations

import ipaddress
import re
import select
import socket
import sys
import threading
from typing import Any, Callable

ResolveFn = Callable[[str, int, int, int], list[Any]]

REFUSED_NETS = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
        "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/4", "240.0.0.0/4",
        "::/96", "fc00::/7", "fe80::/10", "fec0::/10", "ff00::/8", "2001::/32",
    )
)
NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
PROXY_PORTS = (443,)
PROXY_ENV = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")

_HOST_RE = re.compile(r"[A-Za-z0-9.:_-]+")
_CONNECT_RE = re.compile(r"CONNECT (\[[0-9A-Fa-f:.%]+\]|[^\s:\[\]]+):(\d{1,5}) HTTP/1\.[01]")


def refused_address(text: str) -> bool:
    """Return True if *text* is unparsable or falls in ``REFUSED_NETS``."""
    try:
        addr = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return True
    if addr.version == 6:
        v4 = (
            addr.ipv4_mapped
            or addr.sixtofour
            or next((ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF) for n in NAT64 if addr in n), None)
        )
        if v4 is not None:
            return refused_address(str(v4))
    return any(addr.version == net.version and addr in net for net in REFUSED_NETS)


def proxy_target(
    host: str,
    port: int,
    resolve: ResolveFn = socket.getaddrinfo,
) -> tuple[str, list[tuple[int, tuple[Any, ...]]]]:
    """Validate *host*:*port* and return ``(refusal_reason, [(family, sockaddr), ...])``."""
    if port not in PROXY_PORTS:
        return f"port {port} (only {', '.join(map(str, PROXY_PORTS))})", []
    if not host or not _HOST_RE.fullmatch(host):
        return "not a host name", []
    try:
        found = resolve(host, port, 0, socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        return f"does not resolve ({exc})", []

    addrs: list[tuple[int, tuple[Any, ...]]] = []
    seen: set[tuple[int, str]] = set()
    for fam, _, _, _, sa in found:
        if (fam, sa[0]) not in seen:
            seen.add((fam, sa[0]))
            addrs.append((fam, sa))

    bad = [sa[0] for _, sa in addrs if refused_address(sa[0])]
    if bad or not addrs:
        return f"resolves to {', '.join(bad) or 'nothing'} (private, loopback, link-local, CGNAT or not unicast)", []
    return "", addrs


class Proxy:
    """Filtering HTTP CONNECT proxy bound to ``127.0.0.1:<ephemeral_port>``."""

    def __init__(
        self,
        log: Callable[[str], None] | None = None,
        resolve: ResolveFn = socket.getaddrinfo,
    ) -> None:
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(64)
        self.port: int = int(self.srv.getsockname()[1])
        self.log: Callable[[str], None] = log or (lambda line: print(line, file=sys.stderr, flush=True))
        self._resolve = resolve
        self._started = False

    def serve(self) -> None:
        while True:
            try:
                client, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.handle, args=(client,), daemon=True).start()

    def start(self) -> Proxy:
        if not self._started:
            self._started = True
            threading.Thread(target=self.serve, daemon=True).start()
        return self

    def close(self) -> None:
        try:
            self.srv.close()
        except OSError:
            pass

    def __enter__(self) -> Proxy:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def handle(self, client: socket.socket) -> None:
        upstream: socket.socket | None = None
        try:
            client.settimeout(30)
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 16384:
                chunk = client.recv(4096)
                if not chunk:
                    return
                head += chunk

            req_line = head.split(b"\r\n", 1)[0].decode("latin-1")
            m = _CONNECT_RE.fullmatch(req_line)
            if not m:
                why, target, addrs = "not a CONNECT request", req_line[:80], []
            else:
                host, target = m.group(1).strip("[]"), f"{m.group(1)}:{m.group(2)}"
                why, addrs = proxy_target(host, int(m.group(2)), resolve=self._resolve)

            for fam, sa in addrs:
                sock: socket.socket | None = None
                try:
                    sock = socket.socket(fam, socket.SOCK_STREAM)
                    sock.settimeout(15)
                    sock.connect(sa)
                    upstream = sock
                    break
                except OSError as exc:
                    if sock is not None:
                        sock.close()
                    upstream, why = None, f"connect failed ({exc})"

            if upstream is None:
                self.log(f"aas-lite proxy: refused {target} -- {why or 'no address'}")
                status = b"502 Bad Gateway" if addrs else b"403 Forbidden"
                client.sendall(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return

            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            rest = head.split(b"\r\n\r\n", 1)[1]
            if rest:
                upstream.sendall(rest)
            client.settimeout(None)
            upstream.settimeout(None)
            pair = {client: upstream, upstream: client}
            while True:
                ready, _, _ = select.select(list(pair), [], [], 600)
                if not ready:
                    return
                for sock in ready:
                    data = sock.recv(65536)
                    if not data:
                        return
                    pair[sock].sendall(data)
        except OSError:
            return
        finally:
            for sock in (client, upstream):
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
