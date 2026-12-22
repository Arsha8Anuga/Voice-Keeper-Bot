"""24/7 Discord Voice Channel Keeper Bot.

Keeps a Discord bot parked in a configured voice channel with self-deaf/self-mute
enabled, automatic reconnection on disconnects or moves, and clean shutdown for
Docker/Portainer deployments. Structured on commands.Bot so future extensions
(such as a yt-dlp music cog) can be loaded in setup_hook without rewriting.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import os
import signal
import sys
from typing import Optional

import discord
from discord.ext import commands, tasks
from dotenv import load_dotenv


def _parse_bool(value: Optional[str], default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(name: str, value: Optional[str], default: Optional[int] = None) -> int:
    if value is None or not value.strip():
        if default is not None:
            return default
        raise ValueError(f"Missing required environment variable: {name}")
    try:
        return int(value.strip())
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got: {value!r}") from exc


@dataclass(frozen=True)
class BotConfig:
    token: str
    voice_channel_id: int
    reconnect_interval_seconds: int = 30
    reconnect_delay_seconds: int = 3
    self_deaf: bool = True
    self_mute: bool = True
    command_prefix: str = "!"
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "BotConfig":
        load_dotenv()

        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token:
            raise ValueError("Missing required environment variable: DISCORD_TOKEN")

        voice_channel_id = _parse_int("VOICE_CHANNEL_ID", os.getenv("VOICE_CHANNEL_ID"))
        reconnect_interval = max(10, _parse_int("RECONNECT_INTERVAL_SECONDS", os.getenv("RECONNECT_INTERVAL_SECONDS"), 30))
        reconnect_delay = max(1, _parse_int("RECONNECT_DELAY_SECONDS", os.getenv("RECONNECT_DELAY_SECONDS"), 3))

        return cls(
            token=token,
            voice_channel_id=voice_channel_id,
            reconnect_interval_seconds=reconnect_interval,
            reconnect_delay_seconds=reconnect_delay,
            self_deaf=_parse_bool(os.getenv("SELF_DEAF"), True),
            self_mute=_parse_bool(os.getenv("SELF_MUTE"), True),
            command_prefix=os.getenv("COMMAND_PREFIX", "!").strip() or "!",
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        )


logger = logging.getLogger("voice_keeper")


class VoiceKeeperBot(commands.Bot):
    def __init__(self, config: BotConfig) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix=config.command_prefix, intents=intents, help_command=None)
        self.config = config
        self._voice_lock = asyncio.Lock()
        self._shutting_down = False

    async def setup_hook(self) -> None:
        # Future extensions (e.g., cogs/music.py for yt-dlp) can be loaded here:
        # await self.load_extension("cogs.music")
        self.voice_watchdog.change_interval(seconds=self.config.reconnect_interval_seconds)

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (ID: %s)", self.user, self.user.id if self.user else "unknown")
        await self.ensure_voice_connection(reason="startup")
        if not self.voice_watchdog.is_running():
            self.voice_watchdog.start()

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if self._shutting_down or self.user is None or member.id != self.user.id:
            return

        target_id = self.config.voice_channel_id
        after_id = after.channel.id if after.channel else None

        if after_id != target_id:
            logger.warning(
                "Bot voice state changed (before=%s, after=%s). Rejoining channel %s in %ss...",
                before.channel.id if before.channel else None,
                after_id,
                target_id,
                self.config.reconnect_delay_seconds,
            )
            await asyncio.sleep(self.config.reconnect_delay_seconds)
            await self.ensure_voice_connection(reason="voice_state_update")

    async def _resolve_target_channel(self) -> Optional[discord.VoiceChannel | discord.StageChannel]:
        channel = self.get_channel(self.config.voice_channel_id)
        if channel is None:
            try:
                channel = await self.fetch_channel(self.config.voice_channel_id)
            except discord.NotFound:
                logger.error("Voice channel ID %s was not found.", self.config.voice_channel_id)
                return None
            except discord.Forbidden:
                logger.error("Missing permission to access channel ID %s.", self.config.voice_channel_id)
                return None
            except discord.HTTPException as exc:
                logger.error("HTTP error fetching channel ID %s: %s", self.config.voice_channel_id, exc)
                return None

        if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            logger.error(
                "Channel ID %s is %s, expected a VoiceChannel or StageChannel.",
                self.config.voice_channel_id,
                type(channel).__name__,
            )
            return None

        return channel

    async def ensure_voice_connection(self, reason: str) -> None:
        if self._shutting_down or self.is_closed():
            return

        async with self._voice_lock:
            if self._shutting_down or self.is_closed():
                return

            channel = await self._resolve_target_channel()
            if channel is None:
                return

            guild = channel.guild
            vc = guild.voice_client

            try:
                if vc is not None and vc.is_connected():
                    if vc.channel and vc.channel.id == channel.id:
                        return
                    logger.info("Moving voice client to #%s (%s) [reason=%s]", channel.name, channel.id, reason)
                    await vc.move_to(channel)
                    await guild.change_voice_state(
                        channel=channel,
                        self_mute=self.config.self_mute,
                        self_deaf=self.config.self_deaf,
                    )
                    return

                if vc is not None:
                    logger.info("Cleaning up stale voice client before reconnecting [reason=%s]", reason)
                    try:
                        await vc.disconnect(force=True)
                    except Exception:
                        pass

                logger.info(
                    "Connecting to voice channel #%s (%s) in guild '%s' [reason=%s]",
                    channel.name,
                    channel.id,
                    guild.name,
                    reason,
                )
                await channel.connect(
                    timeout=20.0,
                    reconnect=True,
                    self_deaf=self.config.self_deaf,
                    self_mute=self.config.self_mute,
                )
                logger.info("Connected to #%s (%s).", channel.name, channel.id)
            except discord.Forbidden:
                logger.error(
                    "Missing Connect/View Channel permissions for #%s (%s).",
                    channel.name,
                    channel.id,
                )
            except asyncio.TimeoutError:
                logger.warning("Timed out connecting to #%s (%s); watchdog will retry.", channel.name, channel.id)
            except discord.ClientException as exc:
                logger.warning("Voice client exception (%s); will retry on next watchdog cycle.", exc)
            except Exception as exc:
                logger.exception("Unexpected error maintaining voice connection: %s", exc)

    @tasks.loop(seconds=30)
    async def voice_watchdog(self) -> None:
        if self._shutting_down or not self.is_ready():
            return
        await self.ensure_voice_connection(reason="watchdog")

    @voice_watchdog.before_loop
    async def _before_watchdog(self) -> None:
        await self.wait_until_ready()

    async def close(self) -> None:
        self._shutting_down = True
        if self.voice_watchdog.is_running():
            self.voice_watchdog.cancel()

        for vc in list(self.voice_clients):
            try:
                await vc.disconnect(force=True)
            except Exception:
                pass

        await super().close()


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    logging.getLogger("discord.gateway").setLevel(logging.WARNING)
    logging.getLogger("discord.voice_client").setLevel(logging.INFO)


async def _run_bot(config: BotConfig) -> None:
    bot = VoiceKeeperBot(config)
    loop = asyncio.get_running_loop()

    def _request_shutdown(sig_name: str) -> None:
        logger.info("Received %s, shutting down cleanly...", sig_name)
        if not bot.is_closed():
            asyncio.create_task(bot.close())

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown, sig.name)
        except NotImplementedError:
            pass

    async with bot:
        await bot.start(config.token)


def main() -> None:
    try:
        config = BotConfig.from_env()
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        sys.exit(1)

    _configure_logging(config.log_level)
    try:
        asyncio.run(_run_bot(config))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
