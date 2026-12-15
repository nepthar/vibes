"""Transports: TCP, TLS, Unix socket, and stdio. One reader loop serves them all."""

import asyncio
import getpass
import ipaddress
import logging
import os
import ssl as _ssl
import sys
from typing import Awaitable, Callable

from . import auth, commands
from .errors import INVALID_REQUEST, PARSE_ERROR, REFUSED
from .interpreter import Interpreter
from .peercred import peer_credentials
from .protocol import classify, encode_json, encode_text
from .session import Session
from .throttle import BYTES_PER_TOKEN

log = logging.getLogger("drpc")

MAX_LINE = 1 << 20  # 1 MiB per frame
LINGER = 1.0  # seconds to wait for a client to stop sending after we hang up


async def converse(
    service,
    readline: Callable[[], Awaitable[bytes]],
    write: Callable[[bytes], Awaitable[None]],
    session: Session,
) -> None:
    """Serve one connection. Frames are answered strictly in the order they arrive,
    so a client can match replies to requests without looking at ids.

    The first non-blank line may be a handshake hello (see auth.py). After it,
    or after any other first line, the session is open for good."""
    try:
        await service.admit(session)
    except PermissionError as e:
        log.info("refused #%d: %s", session.id, e)
        await write(encode_json(_error(REFUSED, f"connection refused: {e}")))
        return
    english = Interpreter(service, session)
    throttle = service.throttle_for(session)
    user = session.user
    opened = False  # past the handshake

    async def send(data: bytes) -> None:
        if throttle:
            throttle.charge(len(data))
        await write(data)

    while not session.closing:
        if session.user != user:  # logged in: a fresh conversation, and the new user's budget
            user = session.user
            english = Interpreter(service, session)
            throttle = service.throttle_for(session)
        if throttle:
            await throttle.wait()
        try:
            raw = await readline()
        except ValueError:  # line longer than MAX_LINE
            await write(encode_json(_error(INVALID_REQUEST, f"frame exceeds {MAX_LINE} bytes")))
            return
        if not raw:
            return
        if throttle:
            throttle.charge(len(raw))

        kind, payload = classify(raw.decode("utf-8", errors="replace"))
        if kind == "blank":
            continue
        if not opened:
            opened = True
            if kind == "drpc":
                try:
                    await send(encode_json(await auth.handshake(service, session, payload)))
                except auth.HandshakeFailed as e:
                    log.info("handshake failed #%d: %s", session.id, e)
                    await send(encode_json(auth.failure(str(e))))
                    return
                continue
            if service.login == "required":
                await send(encode_json(auth.failure("login required")))
                return

        if kind == "drpc":
            await send(encode_json({"drpc": "error", "message": "handshake messages are only allowed as the first line"}))
        elif kind == "rpc":
            reply = await service.handle_rpc(payload, session)
            if reply is not None:
                await send(encode_json(reply))
        elif kind == "bad_json":
            await send(encode_json(_error(PARSE_ERROR, f"parse error: {payload}")))
        elif kind == "text":
            await send(encode_text(await _english(service, session, english, payload, throttle)))


async def _english(service, session: Session, english: Interpreter, line: str, throttle) -> str:
    if (answer := await commands.answer(service, session, line)) is not None:
        return answer
    if session.user is None and not service.english_for_anonymous:
        return (
            "English is only available to identified users (connect over the Unix socket).\n"
            'Send "help" to see what this service does, or call its methods with JSON-RPC.'
        )
    before = english.tokens_used
    try:
        return await english.reply(line)
    except Exception as e:  # a bug on the English side shouldn't drop the connection
        log.exception("english reply failed")
        return f"[internal error: {type(e).__name__}: {e}]"
    finally:
        if throttle:
            throttle.charge((english.tokens_used - before) * BYTES_PER_TOKEN)


def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _error(code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}}


async def _on_stream(service, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    peer = writer.get_extra_info("peername")
    if isinstance(peer, tuple):  # TCP: (host, port, ...)
        tls = writer.get_extra_info("ssl_object") is not None
        session = Session("tls" if tls else "tcp", f"{peer[0]}:{peer[1]}")
    else:
        session = Session("unix")
        if cred := peer_credentials(writer.get_extra_info("socket")):
            session.uid, session.pid, session.user = cred.uid, cred.pid, cred.username
    log.info("connect #%d %s %s", session.id, session.peer or session.transport, session.user or "")

    async def write(data: bytes) -> None:
        writer.write(data)
        await writer.drain()

    try:
        await converse(service, reader.readline, write, session)
        await _linger(reader, writer)
    except (ConnectionResetError, BrokenPipeError):
        pass
    finally:
        log.info("disconnect #%d", session.id)
        writer.close()


async def _linger(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Close gently when we hang up first (a failed handshake, or quit).

    Closing a socket that still has unread input makes the kernel send a
    reset, which can destroy our last reply before the client reads it. So
    say we're done writing, and discard what the client already sent, briefly.
    """
    if reader.at_eof():
        return
    if writer.can_write_eof():
        writer.write_eof()
    try:
        async with asyncio.timeout(LINGER):
            while await reader.read(65536):
                pass
    except (TimeoutError, ValueError):
        pass


async def _serve_stdio(service) -> None:
    # Reading stdin on a thread works for pipes and ttys alike, which the
    # event loop's pipe support doesn't promise on every platform.
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer

    async def readline() -> bytes:
        return await asyncio.to_thread(stdin.readline, MAX_LINE)

    async def write(data: bytes) -> None:
        stdout.write(data)
        stdout.flush()

    # Whoever can write our stdin started us, so they're our own OS user.
    session = Session("stdio", uid=os.getuid(), pid=os.getppid(), user=getpass.getuser())
    await converse(service, readline, write, session)


def tls_context(certfile: str, keyfile: str | None = None) -> _ssl.SSLContext:
    """A server-side TLS context with Python's defaults (TLS 1.2 and up)."""
    ctx = _ssl.create_default_context(_ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(certfile, keyfile)
    return ctx


async def serve(service, address: str, ssl: _ssl.SSLContext | None = None) -> None:
    """Serve on "host:port", "tls:host:port" (needs `ssl`), "unix:/path", or "stdio"."""
    service.check_config()

    def handler(r, w):
        return _on_stream(service, r, w)

    if address == "stdio":
        await _serve_stdio(service)
        return

    if address.startswith("unix:"):
        path = address.removeprefix("unix:")
        if os.path.exists(path):
            os.unlink(path)
        server = await asyncio.start_unix_server(handler, path, limit=MAX_LINE)
    else:
        tls = address.startswith("tls:")
        if tls and ssl is None:
            raise ValueError(f"{address} needs a certificate (certfile=...)")
        if ssl is not None and not tls:
            raise ValueError(f"got a certificate but {address} isn't a tls: address")
        host, _, port = address.removeprefix("tls:").rpartition(":")
        host = host or "127.0.0.1"
        if service.login != "none" and service.cleartext_login and not tls:
            log.warning(
                "cleartext login is ON for %s: passwords cross the network unencrypted. "
                "Good for development with nc; bad for the open internet.%s",
                address, "" if _is_loopback(host) else " This address is NOT loopback.",
            )
        server = await asyncio.start_server(handler, host, int(port), limit=MAX_LINE, ssl=ssl)

    log.info("%s listening on %s (%d methods)", service.name, address, len(service.methods))
    async with server:
        await server.serve_forever()
