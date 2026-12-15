"""drpc module:service [address] [certfile [keyfile]]
drpc connect address [--cafile FILE] [--netrc FILE]

The first form loads a Service object and serves it, e.g.

    python -m drpc examples.todo:svc 127.0.0.1:7700
    python -m drpc examples.todo:svc unix:/tmp/todo.sock
    python -m drpc examples.todo:svc stdio
    python -m drpc examples.todo:svc tls:0.0.0.0:7701 cert.pem key.pem

The second connects to a running service like nc, logging in with your
~/.netrc entry for that host if there is one (see drpc/connect.py).
"""

import importlib
import sys

from .service import Service


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    if argv[0] == "connect":
        from . import connect

        return connect.main(argv[1:])
    module_name, _, attr = argv[0].partition(":")
    sys.path.insert(0, ".")
    service = getattr(importlib.import_module(module_name), attr or "svc")
    if not isinstance(service, Service):
        print(f"{argv[0]} is not a drpc.Service", file=sys.stderr)
        return 2
    address = argv[1] if len(argv) > 1 else "127.0.0.1:7700"
    service.run(address, certfile=argv[2] if len(argv) > 2 else None, keyfile=argv[3] if len(argv) > 3 else None)
    return 0



def cli() -> None:
    sys.exit(main(sys.argv[1:]))


if __name__ == "__main__":
    cli()
