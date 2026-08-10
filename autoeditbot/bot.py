"""Discord client wiring."""

from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from autoeditbot.config import Settings, get_settings
from autoeditbot.media.ffmpeg import binaries_available
from autoeditbot.media.operations import OperationError

log = logging.getLogger(__name__)

EXTENSIONS = ("autoeditbot.cogs.edit", "autoeditbot.cogs.tools")


class ErrorReportingTree(app_commands.CommandTree):
    """Turns command failures into a readable Discord reply instead of a silent traceback."""

    async def on_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = getattr(error, "original", error)
        if isinstance(original, OperationError):
            message = str(original)
        else:
            log.exception("Command %s failed", interaction.command, exc_info=original)
            message = "Something went wrong running that command."
        if interaction.response.is_done():
            await interaction.followup.send(message)
        else:
            await interaction.response.send_message(message, ephemeral=True)


class AutoEditBot(commands.Bot):
    def __init__(self, settings: Settings | None = None) -> None:
        super().__init__(
            command_prefix="!autoedit ",
            intents=discord.Intents.default(),
            tree_cls=ErrorReportingTree,
        )
        self.settings = settings or get_settings()

    async def setup_hook(self) -> None:
        for extension in EXTENSIONS:
            await self.load_extension(extension)
        if self.settings.dev_guild_id:
            guild = discord.Object(id=self.settings.dev_guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("Synced commands to dev guild %s", self.settings.dev_guild_id)
        else:
            await self.tree.sync()
            log.info("Synced global commands")

    async def on_ready(self) -> None:
        log.info("Logged in as %s", self.user)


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
