# pygdo-irc
[PyGDO](https://github.com/gizmore/pygdo) module to add an IRC connector. Basic IRC functionality.

## Installation

```
cd pygdo
./gdo_adm.sh provide -y irc
pygdo add_server name01 IRC tcps://irc.wechall.net:6697
```


#### License

This is proprietary software licensed under the PyGDOv8 License
# Connecting a new server

Staff can use `$irc.connect <name> <tcp://host:port|tcps://host:port>`.
Certificate verification is enabled by default (`--cert=1`). For a trusted
test server, `--cert=0` disables TLS certificate and hostname verification;
this setting is saved with that server after registration and applies to its
reconnects as well. TLS encryption remains enabled for `tcps://`, but without
verification the peer's identity is not authenticated.
The server is initially temporary: IRC `001` publishes `irc_registered`,
which persists it before any bot user is created. Existing persisted servers
are not inserted again on reconnect. Existing or pending names are rejected.

The initial connection has a 60-second registration timeout. Failed attempts
are disconnected and discarded. Successful connections become managed Dog
servers, and the caller receives the actual nickname plus a `/msg <nick> $ping`
example using the server's command prefix. Use this in the running Dog for a
long-lived connection; a one-shot CLI process cannot retain a live socket.
`add_server` remains available to save configuration without connecting first.
# Raw IRC commands

Admins can send `$irc.raw [<server ID>] <command...>`. Omit the numeric server
ID to use the current message's server, or use `--server=<ID>` explicitly.
For example: `$irc.raw WHOIS Dog` or `$irc.raw 3 WHOIS Dog`.
Only connected IRC servers accept commands; embedded line breaks are rejected.

## Dog live log

The IRC reader records each nonempty input frame before dispatch. The writer
records each attempted wire write once, after the socket drains or fails.
Queued messages are logged per wire chunk, not again when queued; raw protocol
commands use the same writer. `written` means the local socket drained, not an
acknowledgement from the server. Connection and dispatch status use
`dir=state`.

```text
2026-12-04T10:00:00.000+00:00 DOG_FLOW connector=irc server=example layer=wire dir=in event=PING args=<redacted> status=received
2026-12-04T10:00:00.001+00:00 DOG_FLOW connector=irc server=example layer=wire dir=out event=PONG args=<redacted> status=written
```

Protocol arguments are omitted unless explicitly recognized: for example a
CAP action, an individual MODE flag, or a NickServ action name. Message text,
targets, prefixes, tags, passwords, keys and authentication payloads are not
written by the wire logger. Unknown commands are logged as `OTHER`. This
changes logging only; it does not change IRC parsing or routing.
Keep `layer=wire` separate from the core's `layer=message` when counting
messages: one message handoff can produce multiple wire frames.

## Support requests

`$urgent <message>` privately forwards one line (up to 500 characters) to all
staff users currently known to be online on connected servers, including other
networks. Only the supplied text, sender name, and source server/channel are
forwarded, not conversation history. No recipient configuration is necessary.
The reply reports how many sends were queued; it does not confirm receipt or
promise an immediate answer. This is not an emergency service.
Requests are limited to one per user per minute and one per source server every
ten seconds. With no online staff, the command reports that forwarding is unavailable.

## Ideas

- Explore IRC autojoin; the intended configuration and behavior are still open.
- Explore `$nolog <text>` for an individual message: Dog would neither log nor
  process the marked text or forward it to Mira. Other IRC participants,
  clients and servers could still see or record it. This is a proposal, not
  an implemented privacy guarantee.
## Registering and signing in from IRC

Dog accounts are tied to a nickname on a particular IRC network. Having
`admin`, `staff`, or another permission listed by `$whoami` does not sign you
in. If it also says `not_authenticated`, the current IRC session still needs
authentication before you can use commands that require it.

Use the bot's actual nickname on your network and its configured command
prefix (`$` in these examples). Start by sending the bot a **private message**:

```text
/msg <bot-nick> $help register
/msg <bot-nick> $help login
```

- If you have never registered this nickname with Dog, use `$register
  --password=<unique-dog-password>` privately. If the instance requires an
  email address, add `--email=<your-email>` and follow the activation email.
- If you have already registered, or after activation, use `$login
  --password=<your-dog-password>` privately from the same nickname. Check the
  result with `$whoami`.

Use a trusted, TLS-protected connection and a password you do not use anywhere
else. Never enter it in a public channel. If the bot says a method does not
work in private, check the command and prefix with help or ask the instance
admin; don't retry a password-bearing command in public. `$super` is not a
login command. Dog registration is also separate from a network's NickServ
registration; supported networks may offer NickServ-based autologin.

## IRC network autologin

For an existing WHOIS autologin probe on the configured `euirc` server, numeric
307 means the nickname is registered; it does not itself authenticate the
sender. Dog asks NickServ for `STATUS <nick>` and accepts only a matching,
unexpired response of `3` from `NickServ!services@euirc.net`, addressed to its
own nick. Status 0, 1 and 2 do not grant access. Pending checks are invalidated
on nick change, quit or reconnect, and the command replay is discarded if the
verified user or connection has disappeared. The service host is deliberately
restricted to the one observed on euIRC; other network formats require separate
verification.

On `germanleets`, a server-origin 307 addressed to Dog with the observed text
`is identified for this nick` confirms a matching pending WHOIS probe. It uses
the same expiry, disconnect and guarded command-replay checks as 330. Other
307 text and other networks are not treated as GermanLeets authentication.
On `rizon`, the same guarded probe handling accepts the observed server reply
`has identified for this nick`, addressed to Dog. This relies on the IRC
connection being trustworthy; TLS certificate verification protects against
an impersonated server and should be enabled for security-sensitive access.
