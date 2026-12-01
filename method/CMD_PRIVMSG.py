import asyncio

from gdo.base.Application import Application
from gdo.base.GDT import GDT
from gdo.base.Message import Message
from gdo.base.Render import Mode
from gdo.core.GDO_Session import GDO_Session
from gdo.core.GDT_UInt import GDT_UInt
from gdo.core.GDT_UserType import GDT_UserType
from gdo.date.GDT_Duration import GDT_Duration
from gdo.irc.IRCCommand import IRCCommand
from gdo.irc.method.autologin import autologin


class CMD_PRIVMSG(IRCCommand):

    @staticmethod
    def should_probe_autologin(message: Message) -> bool:
        """Only authenticate IRC users when they actually invoke a command.

        ``Message.get_trigger()`` resolves a channel trigger when present and
        otherwise the server trigger, so this also keeps private messages on
        the server-trigger path.
        """
        return (not Message.is_trigger_query(message._message)
                and message._message.startswith(message.get_trigger()))

    def gdo_is_notice(self) -> bool:
        """Whether this incoming text used IRC NOTICE rather than PRIVMSG."""
        return False

    @classmethod
    def gdo_method_config_server(cls) -> list[GDT]:
        return [
            GDT_UInt('max_msg_len').initial('512'),
            # One reply per second is deliberately conservative for IRC.
            # Operators may adapt both values per server in the method config.
            GDT_Duration('flood_period').not_null().initial('1s').min(0),
            GDT_UInt('flood_burst').not_null().initial('1').min(1).max(20),
        ]

    def get_max_msg_len(self) -> int:
        return self.get_config_server_value('max_msg_len')

    async def gdo_execute(self) -> GDT:
        if not self._irc_prefix or len(self._irc_params) < 2:
            return self.empty()
        line = self._irc_params[1]
        self._env_user = await self.irc_user(self._irc_prefix)
        if self._env_user.is_type(GDT_UserType.BOT):
            return self.empty()
        self._env_session = GDO_Session.for_user(self._env_user)
        rec_name = self._irc_params[0]
        if rec_name.startswith('#'):
            self._env_channel = self.irc_channel(rec_name)
        message = Message(line, Mode.render_irc).env_copy(self)
        message._platform_authenticated = bool(self._env_user._authenticated)
        # Keep the IRC transport distinction available to opt-in consumers
        # after the message has entered the connector-neutral event pipeline.
        message._mira_notice = self.gdo_is_notice()
        if (self.should_probe_autologin(message) and
                (not self._env_user._authenticated or self._env_user.get_name_sid() in autologin.PENDING) and
                (self._env_user.get_name_sid() in autologin.PENDING or
                 Application.TIME >= autologin.FAILED_UNTIL.get(self._env_user.get_name_sid(), 0))):
            await autologin().env_copy(self).maybe_probe(self._env_user, message)
            return self.empty()
        return message.execute()
