# Discord Voice Keeper

Minimal 24/7 Discord bot built with `discord.py` that stays connected to a single voice channel with `self_deaf` and `self_mute` enabled, automatically reconnects on voice server drops or manual moves, and shuts down cleanly under Docker/Portainer.

## 1. Discord Bot Setup

1. Open the Discord Developer Portal, create an application, and add a **Bot**.
2. Copy the **Bot Token** (`DISCORD_TOKEN`). No privileged intents are required for idle voice-keeping.
3. Under **OAuth2 -> URL Generator**, select scope `bot` and permissions **View Channels** and **Connect**, then invite the bot to your server.
4. Enable **Developer Mode** in Discord settings, right-click the target voice channel, and click **Copy Channel ID** (`VOICE_CHANNEL_ID`).

## 2. Deploy via Portainer

### Option A: Build on Host + Deploy Stack in Portainer (Recommended)
Extract this archive on your Linux server, build the image once, and run it as a Portainer Stack:

```bash
unzip discord-voice-keeper.zip
cd discord-voice-keeper
docker compose build
```

In Portainer, go to **Stacks -> Add stack**, paste `docker-compose.yml` (remove the `build:` block if deploying purely from the prebuilt `discord-voice-keeper:latest` image), and add `DISCORD_TOKEN` and `VOICE_CHANNEL_ID` under **Environment variables**.

### Option B: Portainer Stack from Git Repository
Push this folder to a private Git repository, then in Portainer go to **Stacks -> Add stack -> Repository**, point to the repo, and set `DISCORD_TOKEN` and `VOICE_CHANNEL_ID` under **Environment variables**.

## 3. Local Testing (Without Docker)

```bash
cp .env.example .env
# Edit .env with your token and channel ID
pip install -r requirements.txt
python bot.py
```

## 4. Extending Later with `yt-dlp`

When you are ready to add music playback:
1. Add `ffmpeg` to the `apt-get install` step in `Dockerfile` and `yt-dlp` to `requirements.txt`.
2. Add a `cogs/music.py` cog and load it inside `VoiceKeeperBot.setup_hook()` in `bot.py`.
3. Mount a `./cookies.txt:/app/cookies.txt:ro` volume in `docker-compose.yml` if YouTube requires authenticated cookies from your server IP.
