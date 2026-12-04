"""Metadata-only IRC wire logging for Dog's combined stdout/stderr log."""

import re
from datetime import datetime, timezone

from gdo.base.Application import Application


_COMMANDS = frozenset("""
    AUTHENTICATE AWAY BATCH CAP CHATHISTORY CHGHOST ERROR FAIL INFO INVITE
    ISON JOIN KICK KILL LIST LUSERS MODE MONITOR MOTD NAMES NICK NOTE
    NOTICE OPER PART PASS PING PONG PRIVMSG QUIT REHASH SETNAME SQUIT
    STATS TAGMSG TIME TOPIC USER USERHOST VERSION WALLOPS WARN WHO WHOIS WHOWAS
""".split())
_CAP_ACTIONS = {'LS', 'LIST', 'REQ', 'ACK', 'NAK', 'NEW', 'DEL', 'END'}
_SINGLE_MODES = {sign + mode for sign in '+-' for mode in 'abcehiklmnopqrstuvzI'}
_SERVICE_ACTIONS = {
    'nickserv': {'IDENTIFY', 'STATUS', 'REGISTER', 'GHOST', 'RECOVER', 'RELEASE'},
    'chanserv': {'ACCESS', 'AOP', 'DEOP', 'OP', 'VOICE', 'DEVOICE'},
}


def describe_frame(line: str) -> str:
    """Return only protocol vocabulary and explicitly allowed argument values."""
    head = line.lstrip()
    if head.startswith('@'):
        head = head.partition(' ')[2].lstrip()
    if head.startswith(':'):
        head = head.partition(' ')[2].lstrip()
    if not head:
        return 'event=MALFORMED'
    tokens = head.split(None, 3)
    command = tokens[0].upper()
    if command not in _COMMANDS and not re.fullmatch(r'[0-9]{3}', command):
        return 'event=OTHER'
    args = tokens[1:]
    event = f'event={command}'
    if command in {'PRIVMSG', 'NOTICE', 'TAGMSG'} and args:
        target = args[0]
        service = target.lower()
        if service in _SERVICE_ACTIONS:
            action = args[1].removeprefix(':').upper() if len(args) > 1 else ''
            if action in _SERVICE_ACTIONS[service]:
                return f'{event} scope=service args={service}/{action},<redacted>'
            return f'{event} scope=service args=<redacted>'
        scope = 'channel' if target.startswith(('#', '&', '+', '!')) else 'direct'
        return f'{event} scope={scope} args=<redacted>'
    if command == 'CAP':
        for action in args[:2]:
            if action.upper() in _CAP_ACTIONS:
                return f'{event} args={action.upper()},<redacted>'
    if command == 'MODE' and len(args) > 1 and args[1] in _SINGLE_MODES:
        return f'{event} args=<target>,{args[1]},<redacted>'
    if command == 'JOIN' and args == ['0']:
        return f'{event} args=0'
    return f'{event} args=<redacted>' if args else event


def _emit(server, direction: str, details: str, status: str):
    if not Application.IS_DOG:
        return
    # Configured server labels are useful to operators. Never use the remote
    # prefix or the server URL, which may contain a password.
    name = server.get_name() if server is not None else None
    server_name = re.sub(r'[^A-Za-z0-9_.-]', '_', name[:48]) if isinstance(name, str) else 'unknown'
    timestamp = datetime.now(timezone.utc).isoformat(timespec='milliseconds')
    try:
        print(f'{timestamp} DOG_FLOW connector=irc server={server_name} '
              f'dir={direction} {details} status={status}', flush=True)
    except (OSError, ValueError):
        # A broken log sink must not interrupt the connection.
        pass


def frame(server, direction: str, line: str, status: str):
    if Application.IS_DOG:
        _emit(server, direction, describe_frame(line), status)


def state(server, event: str, status: str, error: Exception | None = None):
    details = f'event={event}'
    if error is not None:
        details += ' error=' + type(error).__name__
    _emit(server, 'state', details, status)
