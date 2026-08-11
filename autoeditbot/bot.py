"""Discord client wiring."""

from __future__ import annotations

import logging
from typing import Any

import discord
from discord.ext import commands

from autoeditbot.config import Settings, get_settings
from autoeditbot.media.ffmpeg import binaries_available
from autoeditbot.media.operations import OperationError

log = logging.getLogger(__name__)

EXTENSIONS = (
    "autoeditbot.cogs.edit",
    "autoeditbot.cogs.filters",
    "autoeditbot.cogs.tools",
)

PREFIXES = ("autoeditbot ", "aeb ")


class AutoEditBot(commands.Bot):
    def __init__(self, settings: Settings | None = None) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(
            command_prefix=commands.when_mentioned_or(*PREFIXES),
            intents=intents,
            case_insensitive=True,
            help_command=commands.DefaultHelpCommand(no_category="Commands"),
        )
        self.settings = settings or get_settings()

    async def setup_hook(self) -> None:
        for extension in EXTENSIONS:
            await self.load_extension(extension)
        await self.retire_slash_commands()

    async def retire_slash_commands(self) -> None:
        """Delete the slash commands left over from before the move to prefix commands.

        The tree is empty now, so syncing it removes whatever Discord still has registered.
        """
        existing = await self.tree.fetch_commands()
        if not existing:
            return
        await self.tree.sync()
        log.info("Removed %d leftover slash commands", len(existing))

    async def on_ready(self) -> None:
        log.info("Logged in as %s, prefixes: %s", self.user, ", ".join(PREFIXES))

    async def on_command_error(
        self, context: commands.Context[Any], exception: commands.CommandError
    ) -> None:
        original = getattr(exception, "original", exception)
        if isinstance(original, OperationError):
            await context.reply(str(original))
        elif isinstance(exception, commands.UserInputError):
            await context.reply(f"{exception}\nTry `aeb help {context.invoked_with}`.")
        elif isinstance(exception, commands.CommandNotFound):
            return
        else:
            log.exception("Command %s failed", context.command, exc_info=original)
            await context.reply("Something went wrong running that command.")


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    if not settings.discord_token:
        raise SystemExit("DISCORD_TOKEN is not set, copy .env.example to .env and fill it in")
    if not binaries_available():
        raise SystemExit("ffmpeg and ffprobe must be installed and on PATH")
    try:
        AutoEditBot(settings).run(settings.discord_token, log_handler=None)
    except discord.LoginFailure as error:
        raise SystemExit(
            "DISCORD_TOKEN was rejected by Discord, check it has not been reset"
        ) from error
    except discord.PrivilegedIntentsRequired as error:
        raise SystemExit(
            "Enable the Message Content Intent for this bot in the Discord Developer Portal "
            "(Bot -> Privileged Gateway Intents), otherwise it cannot read commands"
        ) from error
