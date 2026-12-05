"""Runtime settings.

Two layers, later wins:
1. `.env` next to the repo (secrets and machine paths, written by the installer).
2. `settings.json` in the data folder (everything the Settings screen edits).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = PACKAGE_DIR / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
MODELS_DIR = ASSETS_DIR / "models"
WEB_DIR = PACKAGE_DIR / "web"

load_dotenv(REPO_ROOT / ".env", override=False)


def _add_tool_dirs() -> None:
    """Put the installer's private tools folder (ffmpeg, deno) first on PATH for this process only."""
    tools = os.environ.get("ARXCLIPS_TOOLS_DIR", "").strip()
    if not tools:
        return
    root = Path(tools).expanduser()
    dirs = [root / "ffmpeg" / "bin", root / "deno", root / "uv"]
    found = [str(d) for d in dirs if d.is_dir()]
    if found:
        os.environ["PATH"] = os.pathsep.join(found + [os.environ.get("PATH", "")])


_add_tool_dirs()


def _default_data_dir() -> Path:
    env = os.environ.get("ARXCLIPS_DATA_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "ArxClips"


DATA_DIR = _default_data_dir()

# Defaults for everything the Settings screen can change.
DEFAULTS: Dict[str, Any] = {
    # Brand and credit
    "brand_text": "GTA 6 AUTOPSY",
    "brand_logo_path": "",
    "brand_position": "top-right",  # top-right | top-left | bottom-left | off
    "credit_default": True,  # Auto credit: show "clip: @creator" on clips made from links
    "brand_on_links": True,  # Auto brand tag on clips made from links
    "brand_on_files": False,  # Auto brand tag on your own files (monologues): off
    # Captions (Comic Sticker)
    "captions_enabled": True,
    "emojis_enabled": True,
    "caption_font": "Anton",  # Anton | Archivo Black
    "caption_font_size": 104,
    "caption_y": 0.70,  # centre of the caption block, as a share of frame height
    "caption_max_chars_per_line": 16,
    "caption_tilt_deg": 3.0,
    # Clip finding
    "clip_length": "auto",  # auto | short | medium | long
    "max_clips": 10,
    "min_score": 0,
    "framing": "auto",  # auto | face | action | split | fit
    # Output
    "output_fps_cap": 60,
    "video_bitrate": "14M",
    "loudness_lufs": -14.0,
    # Transcription
    "whisper_model": "large-v3",
    "whisper_language": "",  # empty = auto detect
    "whisper_device": "auto",  # auto | cuda | cpu
    # Language model
    "llm_provider": "auto",  # auto | anthropic | openai | ollama
    "anthropic_model": "claude-opus-5-5",
    "anthropic_effort": "high",
    "openai_model": "gpt-5.1",
    "ollama_model": "qwen2.5:7b-instruct",
    "ollama_url": "http://127.0.0.1:11434",
    # Folders
    "export_dir": "",  # empty = <data>/exports
}

_lock = threading.Lock()


class Settings:
    """Mutable settings backed by settings.json in the data folder."""

    def __init__(self, data_dir: Path = DATA_DIR):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "settings.json"
        self._values: Dict[str, Any] = dict(DEFAULTS)
        self._load()

    def _load(self) -> None:
        env_overrides = {
            "llm_provider": os.environ.get("ARXCLIPS_LLM_PROVIDER"),
            "anthropic_model": os.environ.get("ARXCLIPS_ANTHROPIC_MODEL"),
            "openai_model": os.environ.get("ARXCLIPS_OPENAI_MODEL"),
            "ollama_model": os.environ.get("ARXCLIPS_OLLAMA_MODEL"),
            "whisper_model": os.environ.get("ARXCLIPS_WHISPER_MODEL"),
            "whisper_device": os.environ.get("ARXCLIPS_WHISPER_DEVICE"),
            "brand_text": os.environ.get("ARXCLIPS_BRAND_TEXT"),
        }
        for key, value in env_overrides.items():
            if value is not None and value != "":
                self._values[key] = value
        if self.path.is_file():
            try:
                stored = json.loads(self.path.read_text(encoding="utf-8"))
                for key, value in stored.items():
                    if key in DEFAULTS:
                        self._values[key] = value
            except (OSError, ValueError):
                pass

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._values:
            return self._values[key]
        return DEFAULTS.get(key, default)

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def as_dict(self) -> Dict[str, Any]:
        return dict(self._values)

    def update(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        with _lock:
            for key, value in changes.items():
                if key not in DEFAULTS:
                    continue
                default = DEFAULTS[key]
                if isinstance(default, bool):
                    value = bool(value)
                elif isinstance(default, int) and not isinstance(default, bool):
                    value = int(value)
                elif isinstance(default, float):
                    value = float(value)
                else:
                    value = "" if value is None else str(value)
                self._values[key] = value
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._values, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        return self.as_dict()

    @property
    def export_dir(self) -> Path:
        custom = self.get("export_dir")
        return Path(custom).expanduser() if custom else self.data_dir / "exports"


def secret(name: str) -> str:
    """Read an API key from the environment (.env is already loaded)."""
    return (os.environ.get(name) or "").strip()


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings(data_dir: Path | None = None) -> Settings:
    """Used by tests and the CLI to point at another data folder."""
    global _settings, DATA_DIR
    if data_dir is not None:
        DATA_DIR = Path(data_dir)
    _settings = Settings(DATA_DIR)
    return _settings
