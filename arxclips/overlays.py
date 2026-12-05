"""Which brand tag and credit a run gets.

Each run picks, for the brand tag and for the credit:
  auto    links get them, your own files don't (settings can change both)
  on      brand: the Settings brand text or logo; credit: the link's creator or the handle given
  off     nothing
  custom  your own text for this run
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple

MODES = ("auto", "on", "off", "custom")


def normalize_mode(value: Any, text: str = "") -> Tuple[str, str]:
    """Turn what a form, API call or CLI flag sent into (mode, text).

    Accepts the mode words, booleans (old clients sent credit=true/false),
    or any other string as custom text.
    """
    text = (text or "").strip()
    if isinstance(value, bool):
        return ("on" if value else "off"), text
    v = str(value if value is not None else "").strip()
    low = v.lower()
    if low in ("", "auto", "default"):
        return ("custom" if text else "auto"), text
    if low in ("on", "true", "1", "yes"):
        return "on", text
    if low in ("off", "false", "0", "no", "none"):
        return "off", ""
    if low == "custom":
        return ("custom" if text else "off"), text
    return "custom", v


def credit_text(handle_or_text: str) -> str:
    """'@someone' or 'someone' -> 'clip: @someone'; text with a space or colon is used as written."""
    t = (handle_or_text or "").strip()
    if not t:
        return ""
    if " " in t or ":" in t:
        return t[:60]
    return f"clip: @{t.lstrip('@')}"[:60]


def resolve_credit(opts: Mapping[str, Any], source_kind: str, link_credit: str, settings: Mapping[str, Any]) -> str:
    """link_credit is the ready-made "clip: @handle" from the download (empty for files)."""
    mode = opts.get("credit_mode")
    custom = (opts.get("creator") or opts.get("credit_text") or "").strip()
    if mode is None:  # jobs made before per-run modes
        legacy = opts.get("credit")
        mode, custom = normalize_mode(legacy if legacy is not None else "auto", custom)
    if mode == "off":
        return ""
    if mode == "custom":
        return credit_text(custom)
    if mode == "on":
        return credit_text(custom) if custom else link_credit
    # auto
    if custom:
        return credit_text(custom)
    if source_kind == "url" and settings.get("credit_default", True):
        return link_credit
    return ""


def resolve_brand(opts: Mapping[str, Any], source_kind: str, settings: Mapping[str, Any]) -> Dict[str, str]:
    """{'text', 'logo'} for the run; both empty means no brand tag."""
    mode = opts.get("brand_mode") or "auto"
    custom = (opts.get("brand_text") or "").strip()
    if mode == "off":
        return {"text": "", "logo": ""}
    if mode == "custom" and custom:
        return {"text": custom[:40], "logo": ""}
    if mode == "auto":
        key = "brand_on_links" if source_kind == "url" else "brand_on_files"
        if not settings.get(key, source_kind == "url"):
            return {"text": "", "logo": ""}
    text = str(settings.get("brand_text") or "")
    logo = str(settings.get("brand_logo_path") or "")
    if settings.get("brand_position") == "off":
        return {"text": "", "logo": ""}
    return {"text": text, "logo": logo}


def clip_brand(opts: Mapping[str, Any], source_kind: str, settings: Any, clip_on: bool) -> Dict[str, str]:
    """Brand for one clip. A clip whose tag was switched on in review shows it
    even when the run left it off: the run's own text if it had one, else Settings."""
    if not clip_on:
        return {"text": "", "logo": ""}
    brand = resolve_brand(opts, source_kind, settings)
    if any(brand.values()):
        return brand
    forced = dict(opts)
    forced["brand_mode"] = "custom" if (opts.get("brand_text") or "").strip() else "on"
    return resolve_brand(forced, source_kind, settings)


def job_overlay_options(payload: Mapping[str, Any], out: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Read brand/credit choices from a request into job options."""
    out = out if out is not None else {}
    b_mode, b_text = normalize_mode(payload.get("brand", payload.get("brand_mode", "auto")), str(payload.get("brand_text") or ""))
    out["brand_mode"] = b_mode
    if b_mode == "custom":
        out["brand_text"] = b_text[:40]
    c_mode, c_text = normalize_mode(payload.get("credit", payload.get("credit_mode", "auto")), str(payload.get("creator") or payload.get("credit_text") or ""))
    out["credit_mode"] = c_mode
    if c_text and c_mode in ("custom", "on", "auto"):
        out["creator"] = c_text[:60]
    return out
