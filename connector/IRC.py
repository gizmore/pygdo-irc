import asyncio
import ssl
import time
import traceback

from gdo.base.Application import Application
from gdo.base.Exceptions import GDOException, GDOMethodException
from gdo.base.Logger import Logger
from gdo.base.Message import Message
from gdo.base.Method import Method
from gdo.base.Render import Mode
from gdo.base.Util import Random
from gdo.core.Connector import Connector
from gdo.core.GDO_Permission import GDO_Permission
from gdo.core.GDO_User import GDO_User
from gdo.core.GDO_UserPermission import GDO_UserPermission
from gdo.core.GDT_UserType import GDT_UserType
from gdo.irc.connector.IRCReader import IRCReader
from gdo.irc.connector.IRCWriter import IRCWriter
from gdo.irc.connector import IRCFlow


class IRC(Connector):
    """
    IRC Connector for the Dog Chatbot
    """

    _socket: object
    _recv_thread: IRCReader
    _send_thread: IRCWriter
    _event_loop: object
    _own_nick: str
    _own_user: GDO_User
    _last_ping: float|None
    _last_activity: float|None
    _ping_length: float|None
    _ping_watchdog: asyncio.Task|None
    _pending_nick: str|None
    _pending_nick_permanent: bool

    @classmethod
    def gdo_launch_level(cls) -> int:
        return 0

    def __init__(self):
        super().__init__()
        self._socket = None
        self._recv_thread = None
        self._send_thread = None
        self._own_nick = 'Dog'
        self._own_user = None
        self._last_ping = None
        self._last_activity = None
        self._ping_length = None
        self._ping_watchdog = None
        self._pending_nick = None
        self._pending_nick_permanent = False
        self.bot_mode_supported = False
        self._registration_complete = asyncio.Event()
        self._io_tasks = []

    def render_user_connect_help(self) -> str:
        url = self._server.get_url()
        host = url['host']
        port = url['port']
        s = 's' if url['tls'] else ''
        return f'irc{s}://{host}:{port} ({self.get_nickname()})'

    def get_render_mode(self) -> Mode:
        return Mode.render_irc

    def gdo_has_channels(self) -> bool:
        return True

    def tls_context(self, url: dict) -> ssl.SSLContext | None:
        if not url['tls']:
            return None
        context = ssl.create_default_context()
        if not self._server.tls_client_check():
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        return context

    async def gdo_connect(self) -> bool:
        from gdo.irc.method.autologin import autologin
        autologin.invalidate_server(self._server)
        self._registration_complete.clear()
        self.bot_mode_supported = False
        try:
            url = self._server.get_url()
            host = url['host']
            port = url['port']
            self._own_nick = self.get_nickname()
            IRCFlow.state(self._server, 'connection', 'connecting')

            ssl_ctx = self.tls_context(url)

            self._recv_thread = IRCReader(self)
            self._send_thread = IRCWriter(self)
            self._last_ping = None
            self._last_activity = time.monotonic()
            self._ping_length = None

            try:
                recv, send = await asyncio.open_connection(
                    host,
                    port,
                    ssl=ssl_ctx,
                    server_hostname=host if url['tls'] else None,
                )
            except (ConnectionAbortedError, TimeoutError) as ex:
                IRCFlow.state(self._server, 'connection', 'failed', ex)
                Logger.warning(f"IRC {self._server.get_name()}: connection attempt failed: {ex}; will retry")
                self.connect_failed()
                return False
            self._recv_thread.sock = recv
            self._send_thread.sock = send
            if recv and send:
                self._connected = True
                IRCFlow.state(self._server, 'connection', 'connected')
                reader_task = asyncio.create_task(self._recv_thread.run_(), name=self._server.get_name()+"_IRC_READ")
                writer_task = asyncio.create_task(self._send_thread.run_(), name=self._server.get_name()+"_IRC_WRITE")
                self._ping_watchdog = asyncio.create_task(self.watch_pings(), name=self._server.get_name()+"_IRC_PING")
                Application.TASKS.append(reader_task)
                Application.TASKS.append(writer_task)
                Application.TASKS.append(self._ping_watchdog)
                self._io_tasks = [reader_task, writer_task]
                await self.send_user_cmd()
                await asyncio.wait([reader_task, writer_task])
            return self._connected

        except Exception as ex:
            IRCFlow.state(self._server, 'connection', 'failed', ex)
            Logger.exception(ex)
            self.connect_failed()
            return False

    async def gdo_disconnect(self, quit_message: str):
        await self.send_quit(quit_message)
        await asyncio.sleep(0.5)
        # self.gdo_disconnected()

    def gdo_disconnected(self):
        """
        Close the current stream writer. The server loop will construct fresh
        reader/writer instances on reconnect; receiving IRC 001 then triggers
        the persisted auto-join channels again.
        """
        IRCFlow.state(self._server, 'connection', 'disconnected')
        self._server.connection_completed = False
        writer = self._send_thread
        if writer and writer.sock:
            writer.sock.close()
        for task in self._io_tasks:
            if task is not asyncio.current_task():
                task.cancel()
            if task in Application.TASKS:
                Application.TASKS.remove(task)
        self._io_tasks = []
        if self._ping_watchdog:
            self._ping_watchdog.cancel()
            if self._ping_watchdog in Application.TASKS:
                Application.TASKS.remove(self._ping_watchdog)
            self._ping_watchdog = None
        self._recv_thread = None
        self._send_thread = None

    def connection_lost(self, reason: str = 'unexpected IRC connection loss'):
        """Record the originating path before scheduling an IRC reconnect.

        A remote EOF has no exception object, so the generic connector cannot
        otherwise tell us whether a reconnect came from the reader, writer,
        server ERROR command or the local ping watchdog.
        """
        if not self.is_connected() and not self.is_connecting():
            return
        server = self._server.get_name() if self._server else 'unknown server'
        stack = ''.join(traceback.format_stack(limit=12))
        Logger.write('exception.log', f'{server}: IRC connection lost: {reason}\n{stack}', False)
        super().connection_lost()

    def got_ping(self, now: float|None=None):
        """Record a server PING and learn its observed keepalive interval."""
        now = time.monotonic() if now is None else now
        if self._last_ping is not None:
            self._ping_length = now - self._last_ping
        self._last_ping = now
        self._last_activity = now

    def got_activity(self, now: float|None=None):
        """Record any inbound IRC line as proof that the peer is alive."""
        self._last_activity = time.monotonic() if now is None else now

    def ping_timed_out(self, now: float|None=None) -> bool:
        if self._last_activity is None or self._ping_length is None:
            return False
        now = time.monotonic() if now is None else now
        # A learned interval is only an estimate.  Scheduling jitter or a
        # brief busy event loop must not turn the next scheduled server PING
        # into a false local disconnect.  Two intervals retain detection while
        # giving the peer one full grace period.
        return now - self._last_activity > self._ping_length * 2

    async def watch_pings(self):
        while self.is_connected() and Application.RUNNING:
            await asyncio.sleep(1)
            if self.ping_timed_out():
                Logger.warning(f"{self._server.get_name()}: IRC PING timed out")
                self.connection_lost('IRC PING watchdog timed out')
                return

    #########
    # Parse #
    #########

    def get_command(self, name: str) -> Method:
        from gdo.irc.module_irc import module_irc
        mod = module_irc.instance()
        try:
            return mod.get_method(f"CMD_{name}").env_mode(Mode.render_irc).env_server(self._server).env_channel(None).env_user(None, False).env_session(None)
        except GDOMethodException:
            return module_irc.instance().get_method("CMD_NA")

    async def process_message(self, message: str):
        try:
            self.got_activity()
            Application.tick()
            Application.mode(Mode.render_irc)

            IRCFlow.frame(self._server, 'in', message, 'received')

            prefix, command, params = self.parse_message(message)

            # Until registration there is no server ID for users/channels.
            if not self._server.is_persisted() and command not in ('001', 'PING', '432', '433', 'ERROR'):
                return

            cmd = self.get_command(command)
            cmd._message = message
            cmd._irc_prefix = prefix
            cmd._irc_params = params

            result = cmd.gdo_execute()
            while asyncio.iscoroutine(result):
                result = await result
            return result
        except Exception as ex:
            IRCFlow.state(self._server, 'dispatch', 'failed', ex)

    def parse_message(self, message: str):
        prefix = None
        command = None
        params = []

        tokens = message.split(' ')

        if tokens[0].startswith(':'):
            prefix = tokens[0][1:]
            tokens = tokens[1:]

        command = tokens[0]
        tokens = tokens[1:]

        if len(tokens) > 0 and tokens[0].startswith(':'):
            params.append(' '.join(tokens)[1:])
        else:
            while len(tokens) > 0:
                if tokens[0].startswith(':'):
                    params.append(' '.join(tokens)[1:])
                    break
                else:
                    params.append(tokens[0])
                    tokens = tokens[1:]

        return prefix, command, params

    ###########
    # Connect #
    ###########

    def get_nickname(self):
        return self._server.get_username()

    async def send_user_cmd(self, stub: Method = None):
        nickname = self.get_nickname()
        await self.send_raw(f"USER {nickname} {nickname} {nickname} :{nickname}")
        await self.send_raw(f"NICK {nickname}")

    async def send_nick_cmd(self):
        nickname = f"{self.get_nickname()}_{Random.mrand(1, 99):02d}"
        self._own_nick = nickname
        await self.send_raw(f"NICK {nickname}")

    async def change_nick(self, nickname: str, permanent: bool = False):
        """Request a nick change; only CMD_NICK confirms it later."""
        self._pending_nick = nickname
        self._pending_nick_permanent = permanent
        await self.send_raw(f'NICK {nickname}')

    async def nick_changed(self, nickname: str):
        """Apply a server-confirmed own NICK, never a local request alone."""
        if self._pending_nick and nickname.casefold() != self._pending_nick.casefold():
            return False
        self._own_nick = nickname
        configured = self.get_nickname()
        if self._pending_nick_permanent:
            self._server.save_val('serv_username', nickname)
            self._server.save_val('serv_password', None)
        self._pending_nick = None
        self._pending_nick_permanent = False
        if nickname.casefold() == configured.casefold():
            if password := self._server.gdo_val('serv_password'):
                await self.send_raw(f'PRIVMSG NickServ :IDENTIFY {password}')
        return True

    async def send_quit(self, message: str):
        await self.send_raw(f"QUIT {message}")

    ########
    # Send #
    ########
    async def send_raw(self, message: str):
        await self._send_thread.write_now(message)

    async def gdo_send_to_channel(self, message: Message):
        if self._send_thread:
            channel = message._env_channel
            text = message._result
            for line in text.split('\n'):
                if line:
                    msg = message.message_copy().result(line)
                    sender = message._env_reply_to or message._env_user
                    prefix = f'{sender.get_displayname()}: ' if sender and message.wants_sender_prefix() else ''
                    prefix = f'PRIVMSG {channel.get_name()} :{prefix}'
                    await self._send_thread.write(prefix, msg)

    async def gdo_send_to_user(self, message: Message, notice: bool=False):
        if self._send_thread:
            user = message._env_user
            text = message._result
            for line in text.split('\n'):
                if line:
                    msg = message.message_copy().result(line)
                    prefix = f'NOTICE {user.get_name()} :' if notice else f'PRIVMSG {user.get_name()} :'
                    await self._send_thread.write(prefix, msg)

    def gdo_get_dog_user(self) -> GDO_User:
        return self._own_user

    async def setup_dog_user(self, dog_name: str) -> GDO_User:
        self._own_nick = dog_name
        self._own_user = await self._server.get_or_create_user(dog_name)
        self._own_user.save_val('user_type', GDT_UserType.CHAPPY)
        await GDO_UserPermission.grant(self._own_user, GDO_Permission.ADMIN)
        await GDO_UserPermission.grant(self._own_user, GDO_Permission.STAFF)
        await GDO_UserPermission.grant(self._own_user, GDO_Permission.VOICE)
        self._own_user._authenticated = True
        return self._own_user
