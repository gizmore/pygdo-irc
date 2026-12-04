"""IRC wire event names for the separate Dog flow log."""

from gdo.base.Application import Application
from gdo.base.ConnectorFlow import record


_COMMANDS = frozenset("""
    AUTHENTICATE AWAY BATCH CAP CHATHISTORY CHGHOST ERROR FAIL INFO INVITE
    ISON JOIN KICK KILL LIST LUSERS MODE MONITOR MOTD NAMES NICK NOTE
    NOTICE OPER PART PASS PING PONG PRIVMSG QUIT REHASH SETNAME SQUIT
    STATS TAGMSG TIME TOPIC USER USERHOST VERSION WALLOPS WARN WHO WHOIS WHOWAS
""".split())
def describe_frame(line: str) -> str:
    """Read just the command token, never its parameters."""
    head = line.lstrip()
    if head.startswith('@'):
        head = head.partition(' ')[2].lstrip()
    if head.startswith(':'):
        head = head.partition(' ')[2].lstrip()
    if not head:
        return 'MALFORMED'
    command = head.split(None, 1)[0].upper()
    if command in _COMMANDS or (len(command) == 3 and command.isascii() and command.isdigit()):
        return command
    return 'OTHER'


def frame(server, direction: str, line: str, status: str):
    if Application.IS_DOG:
        record(server, direction, describe_frame(line), status, layer='wire', connector='irc')


def state(server, event: str, status: str, error: Exception | None = None):
    record(server, 'state', event, status, layer='wire', connector='irc', error=error)
