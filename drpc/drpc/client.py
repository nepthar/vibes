"""A small blocking client, the kind of thing you'd end up scripting against.

    with Client("127.0.0.1:7700") as c:
        c.call("todo.add", text="buy milk")
        c.todo.add(text="buy milk")   # same thing
        print(c.ask("what's on my list?"))

    with Client("tls:todo.example.com:7701") as c:   # logs in with ~/.netrc's entry, if any
        print(c.welcome["user"])

Connecting sends the handshake hello (see auth.py): with credentials if you
pass them or ~/.netrc has an entry for the host, without otherwise.
"""

import json
import socket
import ssl

from . import auth
from .errors import RpcError
from .protocol import decode_text_line, dumps


class HandshakeError(ConnectionError):
    """The server turned the connection away during the handshake."""


class Client:
    def __init__(
        self,
        address: str = "127.0.0.1:7700",
        timeout: float | None = 300,
        *,
        cafile: str | None = None,
        user: str | None = None,
        password: str | None = None,
        netrc: bool | str = True,
    ):
        """`address` is "host:port", "tls:host:port", or "unix:/path". For TLS,
        `cafile` trusts a specific CA or self-signed cert instead of the system's.

        Credentials are `user` and `password` if given, else the ~/.netrc entry
        for the host (`netrc` can name another file, or be False to skip it).
        """
        if address.startswith("unix:"):
            self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._sock.connect(address.removeprefix("unix:"))
        else:
            tls = address.startswith("tls:")
            host, _, port = address.removeprefix("tls:").rpartition(":")
            host = host or "127.0.0.1"
            self._sock = socket.create_connection((host, int(port)))
            if tls:
                ctx = ssl.create_default_context(cafile=cafile)
                self._sock = ctx.wrap_socket(self._sock, server_hostname=host)
        self._sock.settimeout(timeout)
        self._file = self._sock.makefile("rwb")
        self._next_id = 0
        if user is None and password is None and netrc:
            user, password = auth.netrc_credentials(address, None if netrc is True else netrc) or (None, None)
        self.welcome = self._handshake(user, password)

    def _handshake(self, user, password) -> dict:
        self._send(dumps(auth.hello(user, password)))
        reply = json.loads(self._readline())
        if reply.get("drpc") == "welcome":
            return reply
        self.close()
        if "error" in reply:  # the @svc.authenticate hook refused us before we said anything
            e = reply["error"]
            raise RpcError(e["code"], e["message"], e.get("data"))
        raise HandshakeError(reply.get("message", "handshake failed"))

    def call(self, method: str, *args, **kwargs):
        """Call a method; returns its result or raises RpcError."""
        if args and kwargs:
            raise TypeError("pass params by position or by name, not both")
        self._next_id += 1
        req = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if args or kwargs:
            req["params"] = list(args) if args else kwargs
        self._send(dumps(req))
        resp = json.loads(self._readline())
        if "error" in resp:
            e = resp["error"]
            raise RpcError(e["code"], e["message"], e.get("data"))
        return resp["result"]

    def notify(self, method: str, **params) -> None:
        """Fire and forget: no id, so the server sends nothing back."""
        req = {"jsonrpc": "2.0", "method": method}
        if params:
            req["params"] = params
        self._send(dumps(req))

    def ask(self, text: str) -> str:
        """Say something in English; returns the reply."""
        if "\n" in text:
            raise ValueError("one line at a time: English ends at the newline")
        self._send(text)
        lines = []
        while (line := decode_text_line(self._readline())) is not None:
            lines.append(line)
        return "\n".join(lines)

    def __getattr__(self, name: str) -> "_Path":
        if name.startswith("_"):
            raise AttributeError(name)
        return _Path(self, name)

    def _send(self, line: str) -> None:
        self._file.write(line.encode() + b"\n")
        self._file.flush()

    def _readline(self) -> str:
        raw = self._file.readline()
        if not raw:
            raise ConnectionError("server closed the connection")
        return raw.decode()

    def close(self) -> None:
        self._file.close()
        self._sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class _Path:
    """c.todo.add(...) -> c.call("todo.add", ...)"""

    def __init__(self, client: Client, name: str):
        self._client, self._name = client, name

    def __getattr__(self, name: str) -> "_Path":
        return _Path(self._client, f"{self._name}.{name}")

    def __call__(self, *args, **kwargs):
        return self._client.call(self._name, *args, **kwargs)
