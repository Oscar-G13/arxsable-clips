# Arx Clips Local

Long video in, scored 9:16 clips out, on your own NVIDIA GPU.

Paste a YouTube, Twitch or Kick link (or pick a file). The app transcribes it with Whisper on CUDA,
splits it by topic, finds and scores the strongest moments, frames each one for vertical
(face, facecam-over-gameplay split, action, or fit), burns in Comic Sticker captions with emoji,
credits the creator, adds your brand, and encodes with NVENC. You review the clips, trim or
re-frame any of them, and export the ones you want.

## Install (Windows 11, NVIDIA GPU)

```powershell
git clone -b arx-clips-local https://github.com/Oscar-G13/arxsable-clips.git arx-clips-local
```

```powershell
cd arx-clips-local
```

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows\install.ps1
```

The installer puts uv, ffmpeg (with NVENC) and Deno in `%LOCALAPPDATA%\ArxClips\tools`,
installs Python 3.12 and the app into `.venv`, downloads the Whisper large-v3 model,
writes `.env`, and adds an **Arx Clips** shortcut to the desktop. It changes nothing system-wide.
Put your Anthropic (or OpenAI) key in `.env`, or pass `-AnthropicKey sk-ant-...` to the installer.

## Use

Double-click **Arx Clips** on the desktop. It opens http://localhost:8765.

Command line, from the repo folder:

```powershell
.venv\Scripts\arxclips run "https://www.youtube.com/watch?v=..." --max-clips 8
```

```powershell
.venv\Scripts\arxclips selftest
```

```powershell
.venv\Scripts\arxclips doctor
```

Clips and the library live in `%USERPROFILE%\ArxClips`. Exports go to `%USERPROFILE%\ArxClips\exports`.

## Settings that matter

| Setting | Where | Default |
|---|---|---|
| Brand text or logo | Settings screen | GTA 6 AUTOPSY, top right |
| Credit tag | per job and per clip | on for links |
| Clip length | per job | auto (15 to 60 s) |
| Language model | `.env` `ARXCLIPS_LLM_PROVIDER` | auto: Anthropic, OpenAI, Ollama, rules |
| Whisper model | `.env` `ARXCLIPS_WHISPER_MODEL` | large-v3 |

## Development

```bash
uv sync
```

```bash
uv run pytest -q
```

```bash
uv run arxclips selftest --quick
```

`scripts/dev/make_samples.py` rebuilds the self-test video; `scripts/dev/make_llm_fixture.py` rebuilds
the language-model fixture it uses.

## License

AGPL-3.0. Built on SupoClip's AGPL-3.0 release through Arx Clips. See `NOTICE.md`.
