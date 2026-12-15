"""Text commands the daemon answers itself, without the LLM.

    help [group|method]   canned help (see help.py)
    whoami                who this connection is
    quit                  say goodbye and hang up (also: logout, bye, exit)

A line only counts if it's exactly the command, so "quit bugging me about
taxes" is still English. There's no login command: logging in is part of the
handshake (see auth.py), never something typed into a session.
"""

from . import help
from .session import Session

QUIT_WORDS = frozenset({"quit", "logout", "bye", "exit"})


async def answer(service, session: Session, line: str) -> str | None:
    """The reply to a local command, or None if `line` is for the LLM."""
    words = line.strip().lower().split()
    if len(words) == 1 and words[0] in QUIT_WORDS:
        session.closing = True
        return "Bye."
    if words == ["whoami"]:
        facts = session.describe()
        return f"{facts['user']}\nconnection {facts['connection']}"
    return help.answer(service, line)
