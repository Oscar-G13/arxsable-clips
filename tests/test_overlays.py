"""Brand tag and credit are per-run choices; Auto keeps them off your own files."""
from __future__ import annotations

import pytest

from arxclips.overlays import job_overlay_options, normalize_mode, resolve_brand, resolve_credit

S = {"credit_default": True, "brand_on_links": True, "brand_on_files": False,
     "brand_text": "GTA 6 AUTOPSY", "brand_logo_path": "", "brand_position": "top-right"}
LINK_CREDIT = "clip: @SomeCreator"


def run(payload, kind):
    o = job_overlay_options(payload)
    return resolve_brand(o, kind, S)["text"], resolve_credit(o, kind, LINK_CREDIT if kind == "url" else "", S)


def test_auto_link_gets_brand_and_creator_credit():
    assert run({}, "url") == ("GTA 6 AUTOPSY", LINK_CREDIT)


def test_auto_own_file_is_clean():
    assert run({}, "file") == ("", "")


def test_off_turns_both_off_even_for_links():
    assert run({"brand": "off", "credit": "off"}, "url") == ("", "")


def test_custom_text_for_a_monologue():
    assert run({"brand": "custom", "brand_text": "OSCAR UNFILTERED", "credit": "custom", "creator": "@oscar"}, "file") == \
        ("OSCAR UNFILTERED", "clip: @oscar")


def test_custom_credit_with_spaces_is_used_as_written():
    assert run({"credit": "custom", "creator": "Filmed by Oscar"}, "file")[1] == "Filmed by Oscar"


def test_on_forces_settings_brand_on_a_file():
    assert run({"brand": "on"}, "file")[0] == "GTA 6 AUTOPSY"


def test_settings_change_what_auto_means():
    s = dict(S, brand_on_files=True, brand_on_links=False, credit_default=False)
    o = job_overlay_options({})
    assert resolve_brand(o, "file", s)["text"] == "GTA 6 AUTOPSY"
    assert resolve_brand(o, "url", s)["text"] == ""
    assert resolve_credit(o, "url", LINK_CREDIT, s) == ""


def test_brand_position_off_wins():
    s = dict(S, brand_position="off")
    assert resolve_brand(job_overlay_options({"brand": "on"}), "url", s)["text"] == ""


@pytest.mark.parametrize("value,text,expected", [
    (True, "", ("on", "")), (False, "x", ("off", "x")), ("true", "", ("on", "")), ("none", "", ("off", "")),
    ("auto", "", ("auto", "")), ("", "@me", ("custom", "@me")), ("MY TAG", "", ("custom", "MY TAG")),
    ("custom", "", ("off", "")),
])
def test_normalize_mode(value, text, expected):
    assert normalize_mode(value, text) == expected


def test_old_jobs_without_modes_still_credit():
    assert resolve_credit({"credit": True, "creator": "@old"}, "file", "", S) == "clip: @old"
    assert resolve_credit({"credit": False}, "url", LINK_CREDIT, S) == ""
    assert resolve_credit({}, "url", LINK_CREDIT, S) == LINK_CREDIT
