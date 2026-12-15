"""drpc connect: nc for drpc, with the handshake done for you.

    drpc connect unix:/var/run/com.example.player/drpc.sock
    drpc connect tls:todo.example.com:7701

It connects (over TLS for tls: addresses), sends the hello with the ~/.netrc
entry for that host if there is one, and then just copies stdin to the
server and the server to stdout. Whoever drives it, a person or an LLM's
shell tool, lands in a session that's already logged in, or an open one,
without ever seeing the password. The password never appears on a command
line either. What it connected as goes to stderr; stdout carries only the
protocol.

When stdin ends, it sends "quit" and prints every reply still owed before
exiting, so `printf '...' | drpc connect ADDRESS` works as a one-shot.
"""

import asyncio
import json
import ssl
import sys
import threading
from netrc import NetrcParseError

from . import auth
from .protocol import encode_json
from .server import MAX_LINE

BYE = [b"Bye.\n", b".\n"]  # the reply to our own "quit", which isn't the caller's business


async def _open(address: str, cafile: str | None):
    if address.startswith("unix:"):
        return await asyncio.open_unix_connection(address.removeprefix("unix:"), limit=MAX_LINE)
    tls = address.startswith("tls:")
    host, _, port = address.removeprefix("tls:").rpartition(":")
    host = host or "127.0.0.1"
    ctx = ssl.create_default_context(cafile=cafile) if tls else None
    return await asyncio.open_connection(host, int(port), ssl=ctx, limit=MAX_LINE)


def _read_stdin(loop, queue: asyncio.Queue, stdin) -> None:
    # A daemon thread, so a blocked read never keeps the process alive.
    while line := stdin.readline():
        loop.call_soon_threadsafe(queue.put_nowait, line if line.endswith(b"\n") else line + b"\n")
    loop.call_soon_threadsafe(queue.put_nowait, None)


async def run(address: str, *, cafile: str | None = None, netrc: str | None = None,
              stdin=None, stdout=None, stderr=None) -> int:
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    stderr = stderr or sys.stderr
    try:
        reader, writer = await _open(address, cafile)
    except (OSError, ssl.SSLError) as e:
        print(f"drpc: can't connect to {address}: {e}", file=stderr)
        return 1

    try:
        creds = auth.netrc_credentials(address, netrc)
    except NetrcParseError as e:  # e.g. ~/.netrc readable by others
        print(f"drpc: {e}", file=stderr)
        writer.close()
        return 1
    writer.write(encode_json(auth.hello(*creds) if creds else auth.hello()))
    try:
        welcome = json.loads(await reader.readline())
    except ValueError:
        welcome = {}
    if not isinstance(welcome, dict) or welcome.get("drpc") != "welcome":
        if not isinstance(welcome, dict):
            message = "bad reply"
        elif "error" in welcome:  # refused at connect, before the hello
            message = welcome["error"].get("message")
        else:
            message = welcome.get("message", "no welcome from the server")
        print(f"drpc: {address}: {message}", file=stderr)
        writer.close()
        return 1
    name = " ".join(str(welcome[k]) for k in ("service", "version") if welcome.get(k))
    print(f"connected to {name} as {welcome.get('user') or 'nobody (open session)'}", file=stderr)

    loop = asyncio.get_running_loop()
    lines: asyncio.Queue = asyncio.Queue()
    threading.Thread(target=_read_stdin, args=(loop, lines, stdin), daemon=True).start()
    draining = False

    async def pump_in():
        nonlocal draining
        while (line := await lines.get()) is not None:
            writer.write(line)
            await writer.drain()
        draining = True
        writer.write(b"quit\n")
        await writer.drain()

    async def pump_out():
        held: list[bytes] = []  # after our "quit": hold lines back so its reply can be dropped
        while line := await reader.readline():
            if draining:
                held.append(line)
            else:
                stdout.write(line)
                stdout.flush()
        if held[-2:] == BYE:
            del held[-2:]
        stdout.write(b"".join(held))
        stdout.flush()

    sending = asyncio.create_task(pump_in())
    try:
        await pump_out()
    except (ConnectionError, ssl.SSLError):
        pass
    finally:
        sending.cancel()
        writer.close()
    return 0


def main(argv: list[str]) -> int:
    import argparse

    p = argparse.ArgumentParser(prog="drpc connect", description=__doc__.split("\n\n")[0])
    p.add_argument("address", help='"unix:/path", "tls:host:port", or "host:port"')
    p.add_argument("--cafile", help="trust this CA or self-signed certificate (TLS)")
    p.add_argument("--netrc", help="read credentials from this file instead of ~/.netrc")
    args = p.parse_args(argv)
    return asyncio.run(run(args.address, cafile=args.cafile, netrc=args.netrc))
