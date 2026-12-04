import asyncio
from contextlib import redirect_stdout
from io import StringIO
import unittest
from unittest.mock import AsyncMock, Mock, patch

from gdo.base.Application import Application
from gdo.irc.connector.IRC import IRC
from gdo.irc.connector.IRCFlow import describe_frame
from gdo.irc.connector.IRCWriter import IRCWriter


class IRCFlowTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        mode = patch.object(Application, 'IS_DOG', True)
        mode.start()
        self.addCleanup(mode.stop)
        self.server = Mock()
        self.server.get_name.return_value = 'test'
        self.connector = IRC().server(self.server)
        self.output = StringIO()

    def test_only_allowlisted_argument_values_are_visible(self):
        frames = {
            'CAP REQ :secret-capability': 'event=CAP args=REQ,<redacted>',
            ':s CAP bot ACK :secret-tag': 'event=CAP args=ACK,<redacted>',
            'MODE #secret +k secret-key': 'event=MODE args=<target>,+k,<redacted>',
            'MODE #secret +secret': 'event=MODE args=<redacted>',
            'PRIVMSG NickServ :IDENTIFY secret': 'event=PRIVMSG scope=service args=nickserv/IDENTIFY,<redacted>',
            'PRIVMSG #secret :$login secret': 'event=PRIVMSG scope=channel args=<redacted>',
            '@label=secret :a!b@c NOTICE someone :secret': 'event=NOTICE scope=direct args=<redacted>',
            'AUTHENTICATE secret': 'event=AUTHENTICATE args=<redacted>',
            'PASS secret': 'event=PASS args=<redacted>',
            ':s 903 me :secret': 'event=903 args=<redacted>',
            'secret :anything': 'event=OTHER',
            ':secret': 'event=MALFORMED',
        }
        for line, expected in frames.items():
            with self.subTest(expected=expected):
                self.assertEqual(expected, describe_frame(line))

    async def test_input_record_precedes_any_output_and_keeps_wire_data_intact(self):
        writer = IRCWriter(self.connector)
        writer.sock = Mock(drain=AsyncMock())
        raw = ':remote PING :private-token'

        async def handler():
            self.assertEqual(raw, command._message)
            self.assertEqual(['private-token'], command._irc_params)
            await writer.write_now('PONG private-token')

        command = Mock(gdo_execute=handler)
        with patch.object(Application, 'tick'), patch.object(Application, 'mode'), \
                patch.object(self.connector, 'get_command', return_value=command), redirect_stdout(self.output):
            await self.connector.process_message(raw)

        lines = self.output.getvalue().splitlines()
        self.assertEqual(2, len(lines))
        self.assertIn('dir=in event=PING args=<redacted> status=received', lines[0])
        self.assertIn('dir=out event=PONG args=<redacted> status=written', lines[1])
        self.assertNotIn('private-token', self.output.getvalue())
        writer.sock.write.assert_called_once_with(b'PONG private-token\n')

    async def test_dispatch_error_reports_the_class_not_the_message(self):
        command = Mock(gdo_execute=Mock(side_effect=ValueError('private-handler-detail')))
        with patch.object(Application, 'tick'), patch.object(Application, 'mode'), \
                patch.object(self.connector, 'get_command', return_value=command), redirect_stdout(self.output):
            await self.connector.process_message('PRIVMSG #private :hidden')
        lines = self.output.getvalue().splitlines()
        self.assertEqual(2, len(lines))
        self.assertIn('layer=wire dir=state event=dispatch error=ValueError status=failed', lines[1])
        self.assertNotIn('private', self.output.getvalue())

    async def test_failed_or_cancelled_output_is_not_reported_written(self):
        writer = IRCWriter(self.connector)
        with patch.object(self.connector, 'connection_lost') as lost, redirect_stdout(self.output):
            writer.sock = Mock(drain=AsyncMock(side_effect=OSError('secret-socket-detail')))
            await writer.write_now('PASS secret')
            writer.sock = Mock(drain=AsyncMock(side_effect=asyncio.CancelledError))
            with self.assertRaises(asyncio.CancelledError):
                await writer.write_now('AUTHENTICATE secret')
        lost.assert_called_once_with('writer OSError')
        self.assertIn('event=PASS args=<redacted> status=failed', self.output.getvalue())
        self.assertIn('event=AUTHENTICATE args=<redacted> status=cancelled', self.output.getvalue())
        self.assertNotIn('status=written', self.output.getvalue())
        self.assertNotIn('secret', self.output.getvalue())

    async def test_broken_log_sink_does_not_interrupt_socket_write(self):
        writer = IRCWriter(self.connector)
        writer.sock = Mock(drain=AsyncMock())
        with patch('builtins.print', side_effect=OSError('closed log')):
            await writer.write_now('PING hidden')
        writer.sock.write.assert_called_once_with(b'PING hidden\n')
        writer.sock.drain.assert_awaited_once()
