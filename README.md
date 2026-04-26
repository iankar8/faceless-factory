# faceless-factory

A sketch of a portfolio architecture for faceless YouTube channels. One agent picks topics, writes scripts, produces videos, and uploads them. Each channel is a directory.

**Status:** Architecture is here. Pipeline is written. Nothing has actually run end-to-end yet. Sharing this to show how few moving parts there really are.

## The whole thing in three pieces

```
agents/channel-gm.md          ← The agent (Claude Code subagent definition)
scripts/pipeline.py           ← Image gen + voice + assemble + upload (~380 lines)
skills/youtube-script-writer/ ← Voice rules + structural templates the agent reads
channels/<channel-name>/      ← One directory per channel
  config.json                 ← Niche, format, voice, image style, sponsor targets
  MEMORY.md                   ← What the agent has learned across runs
  output/                     ← Generated videos/audio/captions (gitignored)
```

The agent reads the channel's config + memory, decides what to make, writes a script, calls the pipeline, then rewrites its own memory at the end of every run.

## Production stack — mostly free

| Step | Tool | Cost |
|---|---|---|
| Topic + script | Claude Code agent | (whatever you're paying Claude) |
| Images | Pollinations.ai | Free |
| Voice | ElevenLabs (Flash v2.5) | ~$0.30 per 8-min video |
| Captions | Whisper (local) | Free |
| Video assembly | FFmpeg | Free |
| Upload | YouTube Data API v3 | Free |

A long-form video runs ~$0.30–0.50. A Short is closer to $0.05.

## What's actually here vs. not

**Built:**
- Channel GM agent with a full run protocol (topic → script → produce → upload → update memory)
- Production pipeline: Pollinations → ElevenLabs → Whisper → FFmpeg → YouTube
- Script writing skill with explicit voice rules, banned phrases, and structural templates for long-form and Shorts
- Two example channels: long-form ("Ancient MBA") and Shorts ("Why Is This Like This")

**Not built / not run:**
- Pipeline has never produced a video end-to-end. Unverified.
- No scheduling — would need cron or a fleet manager
- YouTube OAuth flow is referenced but credentials never wired up
- Most channel configs were planned but never scaffolded

## What you'd need to actually run it

1. Move `agents/channel-gm.md` into `~/.claude/agents/` so Claude Code picks it up as a subagent
2. Set `ELEVENLABS_API_KEY` env var
3. `pip install openai-whisper google-api-python-client google-auth google-auth-oauthlib`
4. Install ffmpeg
5. Drop YouTube OAuth creds at `channels/<name>/youtube_credentials.json`
6. Replace the absolute paths in `agents/channel-gm.md` with your local clone path

## A channel config, end-to-end

`channels/ancient-systems/config.json` is the template:
- `niche` and `editorial_stance` define what the agent makes
- `framing_rules` are hard constraints the script must satisfy
- `image_style` is appended to every image prompt
- `topic_sources` are RSS feeds or search corpora the agent pulls from

To add a channel: copy the directory, edit `config.json` and `MEMORY.md`, point the agent at it via `CHANNEL_DIR`.

## Why I'm sharing this

The interesting thing isn't the code — it's how few pieces there are. One agent file, one Python script, one config per channel. The voice/structure rules live in a markdown skill the agent reads before every script.

If you've been thinking about faceless content for your own thing, the moving parts are smaller than they look.
