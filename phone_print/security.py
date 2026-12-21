"""Who may use the helper: its certificate, the account, paired phones and pairing.

The helper can be reached from the internet, so everything here fails closed.
The password is kept only as a salted scrypt hash, a phone's token only as its
SHA-256. Nothing here logs a secret.
"""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import hmac
import ipaddress
import json
import logging
import msvcrt
import os
import secrets
import socket
import ssl
import threading
import time
import unicodedata
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import netinfo

log = logging.getLogger(__name__)

MIN_PASSWORD = 10
MAX_PASSWORD = 256  # fits the pairing request, however the phone writes it
MAX_USERNAME = 100
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1
LAST_USED_EVERY_S = 300  # last use is written at most this often

PAIRING_S = 300
PAIRING_FAILURES = 10
LOCKOUT_FAILURES = 5
LOCKOUT_S = 900
REFUSALS = 30  # more than this many in REFUSALS_WINDOW_S blocks the address
REFUSALS_WINDOW_S = 60
BLOCK_S = 300
MAX_TRACKED = 10_000  # addresses remembered at once

LIMIT_CONCURRENCY = 40
KEEP_ALIVE_S = 5
HANDSHAKE_TIMEOUT_S = 10.0  # a new connection must have finished TLS by then,
HEADER_TIMEOUT_S = 10.0  # and then have sent its request headers within this
MAX_PER_ADDRESS = 15  # connections, counted from the moment they are accepted
# In all. Windows' select() watches at most 512 sockets; stay well under it.
MAX_CONNECTIONS = 200

_VPN_WORDS = ("vpn", "tap-", "tun", "wireguard", "wintun", "tailscale", "zerotier",
              "netbird", "nordlynx", "openvpn")


# -- files shared between threads and processes ------------------------------------

_thread_locks: dict[str, threading.Lock] = {}
_thread_locks_guard = threading.Lock()


@contextmanager
def _locked(path: Path, timeout: float = 10.0):
    """One holder at a time, across threads and processes, for ``path``."""
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _thread_locks_guard:
        lock = _thread_locks.setdefault(str(path).lower(), threading.Lock())
    with lock, open(path.with_name(path.name + ".lock"), "a+b") as handle:
        end = time.monotonic() + timeout
        while True:
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise
                time.sleep(0.01)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _write(path: Path, data: bytes) -> None:
    """Whole or not at all; readable by its owner only where the system supports it."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # a virus scanner may hold the old file briefly
            if attempt == 19:
                raise
            time.sleep(0.05)


# -- certificate -------------------------------------------------------------------

@dataclass(frozen=True)
class CertFiles:
    cert: Path
    key: Path
    fingerprint: str  # SHA-256 of the certificate's DER, 64 hex digits


def _load_certificate(cert: Path, key: Path) -> CertFiles | None:
    """None when the files are missing or do not make a working pair."""
    try:
        der = ssl.PEM_cert_to_DER_cert(cert.read_text(encoding="ascii").strip())
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password="")
    except (FileNotFoundError, ValueError, ssl.SSLError):
        return None
    return CertFiles(cert, key, hashlib.sha256(der).hexdigest())


def _make_certificate(cert: Path, key: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Phone Print")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (x509.CertificateBuilder()
                   .subject_name(name).issuer_name(name)
                   .public_key(private.public_key())
                   .serial_number(x509.random_serial_number())
                   .not_valid_before(now - datetime.timedelta(days=2))
                   .not_valid_after(now + datetime.timedelta(days=365 * 30))
                   .add_extension(x509.SubjectAlternativeName([x509.DNSName("phone-print")]),
                                  critical=False)
                   .sign(private, hashes.SHA256()))
    _write(key, private.private_bytes(serialization.Encoding.PEM,
                                      serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    _write(cert, certificate.public_bytes(serialization.Encoding.PEM))


def ensure_certificate(data_dir: Path) -> CertFiles:
    """The helper's self-signed certificate, made on first use and then kept.

    Phones pin its fingerprint, so it is replaced only if it cannot be used.
    """
    folder = Path(data_dir).resolve() / "tls"
    cert, key = folder / "cert.pem", folder / "key.pem"
    with _locked(cert):
        found = _load_certificate(cert, key)
        if found is None:
            _make_certificate(cert, key)
            found = _load_certificate(cert, key)
            if found is None:
                raise OSError(f"the certificate in {folder} could not be made")
            log.info("made a new certificate")
    return found


# -- account and paired phones -----------------------------------------------------

@dataclass(frozen=True)
class Device:
    id: str
    name: str
    created: float
    last_used: float | None


def accounts_path(data_dir: Path) -> Path:
    return Path(data_dir) / "accounts.json"


def _text(value: str) -> str:
    """The same characters typed on any phone compare equal."""
    return unicodedata.normalize("NFC", value)


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(_text(password).encode("utf-8", "surrogatepass"), salt=salt,
                          n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


def _matches(stored: dict | None, username: str, password: str) -> bool:
    if stored is None:
        return False
    secret = stored["password"]
    # Always hashed, so a wrong name takes as long as a wrong password.
    given = _scrypt(password, bytes.fromhex(secret["salt"]), secret["n"], secret["r"],
                    secret["p"])
    name_ok = hmac.compare_digest(
        _text(username.strip()).encode("utf-8", "surrogatepass"),
        stored["username"].encode("utf-8", "surrogatepass"))
    return hmac.compare_digest(given, bytes.fromhex(secret["hash"])) and name_ok


def fits_sign_in(username: str, password: str) -> bool:
    """Could these be the sign-in? Measured as ``set_password`` measures them."""
    return (len(_text(username.strip())) <= MAX_USERNAME
            and len(_text(password)) <= MAX_PASSWORD)


def _device_name(name: str) -> str:
    return "".join(c for c in name if c.isprintable()).strip()[:60] or "Phone"


def check_sign_in(username: str, password: str) -> str:
    """The username as it will be stored; ValueError says what is wrong."""
    username = _text((username or "").strip())
    if not username or len(username) > MAX_USERNAME or not username.isprintable():
        raise ValueError(f"Type a username of up to {MAX_USERNAME} characters.")
    if not MIN_PASSWORD <= len(_text(password or "")) <= MAX_PASSWORD:
        raise ValueError(f"The password must be {MIN_PASSWORD} to {MAX_PASSWORD} "
                         "characters.")
    return username


class Accounts:
    """The one username and password, and the phones paired with them.

    Read from disk every time, so a change made in another thread, object or
    process counts from the next request.
    """

    def __init__(self, path: Path):
        self.path = Path(path)

    def _read(self) -> dict | None:
        """Call with the lock held. A damaged file is no account: nobody gets in."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except ValueError:
            log.error("%s is damaged; set the password again", self.path.name)
            return None
        ok = isinstance(data, dict) and {"username", "password", "devices"} <= data.keys()
        return data if ok else None

    def _save(self, data: dict) -> None:
        _write(self.path, json.dumps(data, indent=1).encode())

    def _get(self) -> dict | None:
        if not self.path.exists():
            return None
        with _locked(self.path):
            return self._read()

    def has_account(self) -> bool:
        return self._get() is not None

    def username(self) -> str | None:
        data = self._get()
        return data["username"] if data else None

    def set_password(self, username: str, password: str) -> None:
        """Set the sign-in and remove every paired phone."""
        username = check_sign_in(username, password)
        salt = secrets.token_bytes(16)
        secret = {"kind": "scrypt", "salt": salt.hex(), "n": SCRYPT_N, "r": SCRYPT_R,
                  "p": SCRYPT_P,
                  "hash": _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P).hex()}
        with _locked(self.path):
            self._save({"username": username, "password": secret, "devices": []})

    def check_password(self, username: str, password: str) -> bool:
        return _matches(self._get(), username, password)

    def _add(self, data: dict, name: str) -> str:
        """Call with the lock held."""
        token = secrets.token_urlsafe(32)
        data["devices"].append({"id": secrets.token_hex(8), "name": _device_name(name),
                                "token": _digest(token), "created": time.time(),
                                "last_used": None})
        self._save(data)
        return token

    def add_device(self, name: str) -> str:
        """A new token for one phone; only its hash is kept."""
        with _locked(self.path):
            data = self._read()
            if data is None:
                raise ValueError("Set a username and password first.")
            return self._add(data, name)

    def sign_in(self, username: str, password: str, device: str) -> str | None:
        """A token for a new phone if the password is right, else None."""
        before = self._get()
        if not _matches(before, username, password):
            return None
        with _locked(self.path):
            data = self._read()
            # Changed while we were checking: the old password adds nothing.
            if data is None or data["password"] != before["password"]:
                return None
            return self._add(data, device)

    def verify(self, token: str) -> str | None:
        """The device id of a paired phone's token, else None."""
        if not token or not self.path.exists():
            return None
        given = _digest(token)
        with _locked(self.path):
            data = self._read()
            if data is None:
                return None
            for device in data["devices"]:
                if hmac.compare_digest(device["token"], given):
                    now = time.time()
                    if now - (device["last_used"] or 0) >= LAST_USED_EVERY_S:
                        device["last_used"] = now
                        try:
                            self._save(data)
                        except OSError as error:
                            log.warning("last use not recorded (%s)", type(error).__name__)
                    return device["id"]
        return None

    def devices(self) -> list[Device]:
        data = self._get()
        return [Device(d["id"], d["name"], d["created"], d["last_used"])
                for d in data["devices"]] if data else []

    def remove(self, device_id: str) -> None:
        with _locked(self.path):
            data = self._read()
            if data is None:
                return
            data["devices"] = [d for d in data["devices"] if d["id"] != device_id]
            self._save(data)


# -- pairing and slowing strangers down --------------------------------------------

class Pairing:
    """The short time in which a phone may pair, and wrong-password lockouts.

    Keep one for as long as the program runs: lockouts live here.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.attempt = threading.Lock()  # one pairing attempt is judged at a time
        self._lock = threading.Lock()
        self._code: str | None = None
        self._until = 0.0
        self._failed = 0
        self._tries: dict[str, deque] = {}
        self._locked: dict[str, float] = {}

    def open(self) -> str:
        """Open pairing for five minutes; returns the new one-time code."""
        with self._lock:
            self._code = secrets.token_urlsafe(16)
            self._until = self.clock() + PAIRING_S
            self._failed = 0
            return self._code

    def _open_now(self) -> bool:
        if self._code is not None and self.clock() >= self._until:
            self._code = None
        return self._code is not None

    def is_open(self) -> bool:
        with self._lock:
            return self._open_now()

    def check(self, code: str) -> bool:
        with self._lock:
            if not self._open_now():
                return False
            if hmac.compare_digest(code.encode("utf-8", "surrogatepass"), self._code.encode()):
                return True
            self._count_failure()
            return False

    def _count_failure(self) -> None:
        self._failed += 1
        if self._failed >= PAIRING_FAILURES:
            self._code = None

    def fail(self) -> None:
        """A wrong name or password with the right code also counts."""
        with self._lock:
            self._count_failure()

    def close(self) -> None:
        with self._lock:
            self._code = None

    def locked_for(self, address: str) -> float:
        """Seconds this address still has to wait, 0 when it may try."""
        with self._lock:
            return max(0.0, self._locked.get(address, 0.0) - self.clock())

    def record_failure(self, address: str) -> None:
        with self._lock:
            now = self.clock()
            if len(self._tries) >= MAX_TRACKED:
                self._tries.clear()
            tries = self._tries.setdefault(address, deque())
            while tries and now - tries[0] >= LOCKOUT_S:
                tries.popleft()
            tries.append(now)
            if len(tries) >= LOCKOUT_FAILURES:
                self._locked = {a: t for a, t in self._locked.items() if t > now}
                self._locked[address] = now + LOCKOUT_S
                del self._tries[address]

    def clear(self, address: str) -> None:
        with self._lock:
            self._tries.pop(address, None)


class Refusals:
    """Counts refused requests per address; too many get a five minute block."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._seen: dict[str, deque] = {}
        self._blocked: dict[str, float] = {}

    def __len__(self) -> int:
        return len(self._seen) + len(self._blocked)

    def blocked_for(self, address: str) -> float:
        """Seconds of block left, without counting anything."""
        with self._lock:
            return max(0.0, self._blocked.get(address, 0.0) - self.clock())

    def refuse(self, address: str) -> float:
        """Count one refusal; the seconds the address is blocked for, else 0."""
        with self._lock:
            now = self.clock()
            until = self._blocked.get(address, 0.0)
            if until > now:
                return until - now
            self._blocked.pop(address, None)
            if len(self) >= MAX_TRACKED:
                self._prune(now)
            seen = self._seen.setdefault(address, deque())
            while seen and now - seen[0] >= REFUSALS_WINDOW_S:
                seen.popleft()
            seen.append(now)
            if len(seen) <= REFUSALS:
                return 0.0
            del self._seen[address]
            self._blocked[address] = now + BLOCK_S
            return float(BLOCK_S)

    def _prune(self, now: float) -> None:
        self._blocked = {a: t for a, t in self._blocked.items() if t > now}
        self._seen = {a: s for a, s in self._seen.items()
                      if now - s[-1] < REFUSALS_WINDOW_S}
        if len(self) >= MAX_TRACKED:  # a flood from many addresses: start over
            self._seen.clear()
            self._blocked.clear()


# -- who may pair ------------------------------------------------------------------

def _home_networks(adapters: list[netinfo.Adapter], route: str | None):
    """(this PC's home address, its subnet) for each home network."""
    for address in netinfo.home_candidates(adapters, route):
        for adapter in adapters:
            words = f"{adapter.name} {adapter.description}".lower()
            # Without its router's address the router cannot be shut out.
            if (not adapter.up or not adapter.gateways
                    or any(word in words for word in _VPN_WORDS)
                    or netinfo.is_vpn(adapter, netinfo.NETBIRD)):
                continue
            for own, prefix in zip(adapter.addresses, adapter.prefixes):
                # An unknown or absurdly wide subnet would let strangers in.
                if own == address and 8 <= prefix <= 32:
                    yield own, ipaddress.ip_network(f"{own}/{prefix}", strict=False)


def _extra_networks(extra_subnets) -> list:
    """The subnets the owner added in the window; anything too wide is ignored."""
    found = []
    for text in extra_subnets or ():
        try:
            found.append(ipaddress.ip_network(netinfo.vpn_subnet(text)))
        except ValueError:
            continue
    return found


def in_extra_subnet(client: str, extra_subnets, adapters: list[netinfo.Adapter] = (),
                    route: str | None = None) -> bool:
    """Is ``client`` inside a subnet the owner added (a VPN on the router), and not
    on this PC's home network (the owner may have added a subnet that holds it)?"""
    try:
        address = ipaddress.ip_address(client)
    except ValueError:
        return False
    address = getattr(address, "ipv4_mapped", None) or address
    if any(address in network for _, network in _home_networks(list(adapters), route)):
        return False
    return any(address in network for network in _extra_networks(extra_subnets))


def pair_source_allowed(client: str, server: str, adapters: list[netinfo.Adapter],
                        route: str | None, *, away: str = "",
                        extra_subnets=()) -> bool:
    """May ``client``, who reached this PC at address ``server``, try to pair?

    Only this PC, the home network (not the router, which may rewrite the source
    of requests from the internet) and Tailscale, told by the PC's own adapter.
    With ``away`` "zerotier" or "netbird" (the owner's choice in the window), also
    that VPN: the request must arrive on this PC's address on that VPN's adapter
    and come from inside that adapter's subnet. ``extra_subnets`` (added by the
    owner, for a VPN on the router) count only for requests that arrive on this
    PC's home address, and not from their first address (the router's own). A
    router's address is never let in.
    """
    try:
        address = ipaddress.ip_address(client)
    except ValueError:
        return False
    address = getattr(address, "ipv4_mapped", None) or address
    if address.is_loopback:
        return True
    if any(str(address) in a.gateways for a in adapters):
        return False
    if (netinfo.is_tailscale(str(address))
            and server in netinfo.tailscale_adapter_addresses(adapters)):
        return True
    if away in (netinfo.ZEROTIER, netinfo.NETBIRD):
        if any(own == server and address in network
               for own, network in netinfo.vpn_networks(adapters, away)):
            return True
    home = list(_home_networks(adapters, route))
    if any(address in network for _, network in home):
        return True
    if any(own == server for own, _ in home):
        # Not the subnet's first address either: routers keep it for themselves.
        return any(address in network and address != network.network_address + 1
                   for network in _extra_networks(extra_subnets))
    return False


# -- the web server ----------------------------------------------------------------

def _protocol():
    from uvicorn.protocols.http.h11_impl import H11Protocol

    class Guarded(H11Protocol):
        """uvicorn waits for ever for a first request; strangers could fill every
        connection that way."""

        _deadline = None

        def connection_made(self, transport):
            super().connection_made(transport)
            self._deadline = self.loop.call_later(HEADER_TIMEOUT_S, transport.abort)

        def data_received(self, data):
            super().data_received(data)
            if self.cycle is not None:
                self._stop_deadline()

        def connection_lost(self, exc):
            self._stop_deadline()
            super().connection_lost(exc)

        def _stop_deadline(self):
            if self._deadline is not None:
                self._deadline.cancel()
                self._deadline = None

    return Guarded


class _Slots:
    """How many connections are open, in all and from each address."""

    def __init__(self):
        self._lock = threading.Lock()
        self._open: dict[str, int] = {}
        self._total = 0

    def take(self, address: str) -> bool:
        with self._lock:
            if (self._total >= MAX_CONNECTIONS
                    or self._open.get(address, 0) >= MAX_PER_ADDRESS):
                return False
            self._total += 1
            self._open[address] = self._open.get(address, 0) + 1
            return True

    def give_back(self, address: str) -> None:
        with self._lock:
            self._total -= 1
            self._open[address] -= 1
            if not self._open[address]:
                del self._open[address]


class _Accepted(socket.socket):
    """An accepted connection, which gives its place back when closed."""

    slots: _Slots | None = None
    address = ""

    def close(self):
        slots, self.slots = self.slots, None
        if slots is not None:
            slots.give_back(self.address)
        super().close()

    def __del__(self):
        self.close()


class _Listener(socket.socket):
    """Refuses connections over the limit as they arrive, before any TLS work."""

    def __init__(self):
        super().__init__(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
        self.slots = _Slots()

    def accept(self):
        conn, address = super().accept()
        if not self.slots.take(address[0]):
            conn.close()
            raise BlockingIOError  # asyncio: nothing to accept for now
        accepted = _Accepted(conn.family, conn.type, conn.proto, fileno=conn.detach())
        accepted.slots, accepted.address = self.slots, address[0]
        return accepted, address


def listen(host: str, port: int) -> socket.socket:
    """The helper's listening socket, bound; OSError when it cannot be."""
    sock = _Listener()
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # nobody else may take the port
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((host, port))
    except OSError:
        sock.close()
        raise
    return sock


class _Loop(asyncio.SelectorEventLoop):
    """Not Windows' default (Proactor) loop: that one closes the listening socket
    when a client resets before it is accepted, as port scanners do."""

    async def create_server(self, *args, **kwargs):
        if kwargs.get("ssl"):
            kwargs["ssl_handshake_timeout"] = HANDSHAKE_TIMEOUT_S
        return await super().create_server(*args, **kwargs)


def new_loop() -> asyncio.AbstractEventLoop:
    return _Loop()


_NOISE = ("Invalid HTTP request", "Unsupported upgrade", "No supported WebSocket",
          "Exceeded concurrency")


def _quiet(record: logging.LogRecord) -> bool:
    """uvicorn writes these for any stranger; they would push the log out."""
    return not str(record.msg).startswith(_NOISE)


def serve(app, host: str, port: int, **options) -> None:
    """Run until stopped (the command line)."""
    import uvicorn

    listener = listen(host, port)
    config = uvicorn.Config(app, host=host, port=port, **options)
    uvicorn.Server(config).run(sockets=[listener])


def server_options(cert: CertFiles) -> dict:
    """uvicorn settings for every way the helper is started; use with ``listen``."""
    logging.getLogger("uvicorn.error").addFilter(_quiet)  # added once
    return {
        "ssl_certfile": str(cert.cert),
        "ssl_keyfile": str(cert.key),
        "limit_concurrency": LIMIT_CONCURRENCY,
        "timeout_keep_alive": KEEP_ALIVE_S,
        "server_header": False,
        # Never take the caller's address from a header it sent.
        "proxy_headers": False,
        # A line per request would let strangers push everything out of the log.
        "access_log": False,
        "ws": "none",
        "http": _protocol(),
        "loop": "phone_print.security:new_loop",
    }
