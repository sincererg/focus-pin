# focus-pin Agent Instructions (Universal)

This repository provides a **zero-dependency Model Context Protocol (MCP) server** (`mcp_server.py`) and an agent skill (`skills/focus-pin-video/SKILL.md`) for analyzing lecture videos, trading recaps, tutorials, and screenshots.

## Available MCP Tools (7)
- `focus_pin_attention_prefilter` — **[Token-saving first step]** zero-LLM-token local prefilter combining FFmpeg visual scene score, acoustic prosody/RMS/ZCR spikes, silence-to-speech onsets, and optional subtitle keywords with temporal NMS; eliminates junk segments and reports exact visual token savings.
- `focus_pin_status` — inspect API key, FFmpeg/OpenCV, Whisper/ASR, and `yt-dlp` availability.
- `focus_pin_download_video` — download a public video URL + subtitles into `downloads/` using `yt-dlp` + `FFmpeg` (stop and report honestly if a platform requests login/anti-bot verification).
- `focus_pin_extract_keyframes` — extract deduplicated keyframes (`mode="blackboard"` or `"slides"`, supports `demo=true`).
- `focus_pin_analyze_image` — locate 3–5 normalized `[x1, y1, x2, y2]` attention regions on an image.
- `focus_pin_parse_subtitles` — parse `.srt`/`.vtt`/`[MM:SS]` transcripts and align them to keyframes.
- `focus_pin_generate_handout` — compile `problem` / `step` / `mark` / `speech` points into a structured Markdown handout.

## Workflow Guidelines
1. **Always run `focus_pin_attention_prefilter` (or `attention_trigger.py`) before reading video frames into an LLM** so junk/static/silent segments are dropped at 0 Token cost.
2. Follow `skills/focus-pin-video/SKILL.md` for four-category progressive annotation (`problem`, `step`, `mark`, `speech`) and report the `tokenSavedPercent`.
2. When given multiple videos or links, produce individual handouts first and then add a unified cross-video pattern summary document.
3. Never commit `.env`, cookies, `downloads/`, `*.mp4`, or `__pycache__/`.
