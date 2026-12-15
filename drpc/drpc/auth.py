"""The handshake, logging in, and storing passwords.

Logging in is a phase of the connection, not a command. The connection is
the session, the way it is in IMAP, SMTP, and PostgreSQL: a client logs in
once, as it connects, and is that user until it hangs up. No tokens are
issued, so there's nothing to leak, expire, or revoke.

The client's first line may be a hello. It's a JSON object with a "drpc" key
and no "jsonrpc" key, so it can't be mistaken for a request or for English:

    → {"drpc":"hello","user":"alice","password":"…"}      (or just {"drpc":"hello"})
    ← {"drpc":"welcome","protocol":1,"service":"todo","version":"1.4","user":"alice"}

    → {"drpc":"hello","user":"alice","password":"wrong"}
    ← {"drpc":"failure","message":"login failed"}          and the connection closes

A hello is only allowed as the first line. Any {"drpc": ...} line after that
gets {"drpc":"error", ...} and changes nothing, so once a session is open,
nothing typed into it can log in or switch users. That's what lets a
connector (`drpc connect`, or Client) log in from ~/.netrc and then hand the
connection to an LLM that never sees the password.

What a service allows is Service(login=...):

    "none"       (default) A hello must not carry credentials. Identity comes
                 from the transport: the OS user on a Unix socket or stdio.
    "optional"   A hello may log in. Without one, the session is open.
    "required"   The first line must be a hello that logs in. Anything else
                 gets {"drpc":"failure","message":"login required"} and a hang-up.

Passwords travel inside the connection, so it has to be private: TLS, a Unix
socket, or stdio. Over plain TCP a login is refused unless the service sets
cleartext_login=True, which is for development with `nc`, not for the open
internet. A failed login is one fixed message, after a pause, then a hang-up:
one try per connection.
"""

import asyncio
import base64
import hashlib
import hmac
import inspect
import logging
import netrc
import os
from importlib import metadata

from .session import Session

log = logging.getLogger("drpc")

PROTOCOL = 1
LOGIN_MODES = ("none", "optional", "required")
FAIL_DELAY = 1.0  # seconds to wait before saying a login failed
PRIVATE_TRANSPORTS = {"tls", "unix", "stdio", "local"}


class HandshakeFailed(Exception):
    """The handshake didn't work out; the message goes to the client, then the connection closes."""


def is_drpc(msg) -> bool:
    """A handshake-layer message: a JSON object with "drpc" and without "jsonrpc"."""
    return isinstance(msg, dict) and "drpc" in msg and "jsonrpc" not in msg


def failure(message: str) -> dict:
    return {"drpc": "failure", "message": message}


async def handshake(service, session: Session, hello: dict) -> dict:
    """Answer a hello: returns the welcome, or raises HandshakeFailed."""
    if hello.get("drpc") != "hello":
        raise HandshakeFailed(f"expected a hello, got {str(hello.get('drpc'))[:40]!r}")
    if not isinstance(hello.get("protocol", PROTOCOL), int) or hello.get("protocol", PROTOCOL) > PROTOCOL:
        raise HandshakeFailed(f"this server speaks drpc protocol {PROTOCOL}")
    user, password = hello.get("user"), hello.get("password")

    if user is None and password is None:
        if service.login == "required":
            raise HandshakeFailed("login required")
    elif not (isinstance(user, str) and isinstance(password, str)):
        raise HandshakeFailed('a login needs both "user" and "password", as strings')
    else:
        await login(service, session, user, password)

    welcome = {"drpc": "welcome", "protocol": PROTOCOL, "server": f"drpc {drpc_version()}", "service": service.name}
    if service.version:
        welcome["version"] = service.version
    welcome["user"] = None if session.user is None else str(session.user)
    return welcome


async def login(service, session: Session, username: str, password: str):
    """Check a username and password with the service's @svc.password_check hook.

    On success the session becomes that user. Otherwise raises
    HandshakeFailed, without saying which part was wrong.
    """
    if service.login == "none" or service.login_hook is None:
        raise HandshakeFailed("this service has no login")
    if session.transport not in PRIVATE_TRANSPORTS and not service.cleartext_login:
        raise HandshakeFailed(
            "login needs an encrypted connection: connect over TLS or a Unix socket "
            "(the service can set cleartext_login=True for development)"
        )

    hook = service.login_hook
    try:
        if inspect.iscoroutinefunction(hook):
            user = await hook(session, username, password)
        else:  # password hashing is slow on purpose, so keep it off the event loop
            user = await asyncio.to_thread(hook, session, username, password)
    except PermissionError:
        user = None

    if user is None:
        log.info("login failed #%d user=%r", session.id, username)
        await asyncio.sleep(FAIL_DELAY)
        raise HandshakeFailed("login failed")

    session.user, session.logged_in = user, True
    log.info("login #%d as %s", session.id, user)
    return user


# -- the client side -------------------------------------------------------------


def hello(user: str | None = None, password: str | None = None) -> dict:
    msg = {"drpc": "hello", "protocol": PROTOCOL}
    if user is not None or password is not None:
        msg["user"], msg["password"] = user, password
    return msg


def netrc_credentials(address: str, path: str | None = None) -> tuple[str, str] | None:
    """(user, password) for `address` from ~/.netrc (or `path`), if there's an entry.

    The machine name is the host for "host:port" and "tls:host:port", and the
    socket path for "unix:/path". A `default` entry is ignored: credentials
    only go to the server they were written down for.
    """
    if address.startswith("unix:"):
        machine = address.removeprefix("unix:")
    else:
        machine = address.removeprefix("tls:").rpartition(":")[0] or "127.0.0.1"
    try:
        entries = netrc.netrc(path).hosts
    except FileNotFoundError:
        return None
    if machine not in entries:
        return None
    login, _account, password = entries[machine]
    return (login, password) if login and password else None


def drpc_version() -> str:
    try:
        return metadata.version("drpc")
    except metadata.PackageNotFoundError:
        return "dev"


# -- storing passwords -------------------------------------------------------------
#
# scrypt from the standard library, stored as one string:
#     scrypt$<n>$<r>$<p>$<salt>$<hash>     (salt and hash in base64)


def hash_password(password: str, *, n: int = 2**14, r: int = 8, p: int = 1) -> str:
    """A salted scrypt hash of `password`, safe to keep in a file or database."""
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"scrypt${n}${r}${p}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    """True if `password` matches a hash_password() string. Constant-time."""
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)
