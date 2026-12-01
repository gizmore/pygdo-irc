import unittest
from unittest.mock import Mock, AsyncMock

from gdo.base.Application import Application
from gdo.base.Events import Events
from gdo.base.Message import Message
from gdo.base.Render import Mode
from gdo.irc.method.CMD_PRIVMSG import CMD_PRIVMSG
from gdo.irc.method.CMD_NOTICE import CMD_NOTICE
from gdotest.TestUtil import GDOTestCase


class TriggerDiscoveryPrefixTest(unittest.TestCase):
    def test_discovery_does_not_probe_login_even_if_the_prefix_matches(self):
        server = Mock()
        server.get_trigger.return_value = 't'
        self.assertFalse(CMD_PRIVMSG.should_probe_autologin(Message('triggers', Mode.render_irc).env_server(server)))
        self.assertTrue(CMD_PRIVMSG.should_probe_autologin(Message('thelp', Mode.render_irc).env_server(server)))


class PrefixGuardTest(GDOTestCase):
    async def test_malformed_messages_do_not_resolve_users(self):
        Application.EVENTS = Events()
        Application.mode(Mode.render_irc)
        for cls in (CMD_PRIVMSG, CMD_NOTICE):
            for prefix, params in ((None, ['*', 'notice']), ('nick!u@h', [])):
                method = cls()
                method._irc_prefix = prefix
                method._irc_params = params
                method.empty = Mock()
                method.irc_user = AsyncMock()
                await method.gdo_execute()
                method.irc_user.assert_not_awaited()
                method.empty.assert_called_once()
