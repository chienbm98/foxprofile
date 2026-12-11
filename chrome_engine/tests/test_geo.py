"""The locale a profile keeps for the country of its exit IP."""

import json

import pytest

from chrome_engine.geo import GEO_LOCALE_FILE, preferred_locale, remembered_locale


def test_first_locale_is_kept_for_the_country(tmp_path):
    # India has no dominant language: the draw stands and is then kept.
    assert remembered_locale(tmp_path, "IN", "hi-IN") == "hi-IN"
    # Later lookups pick at random again; the profile keeps its first locale.
    assert remembered_locale(tmp_path, "IN", "en-IN") == "hi-IN"
    saved = json.loads((tmp_path / GEO_LOCALE_FILE).read_text(encoding="utf-8"))
    assert saved == {"country": "IN", "locale": "hi-IN"}


@pytest.mark.parametrize(
    ("country", "drawn", "expected"),
    [
        ("US", "es-US", "en-US"),  # 9% speak Spanish; browsers there are en-US
        ("US", "en-US", "en-US"),
        ("VN", "en-VN", "vi-VN"),
        ("BR", "en-BR", "pt-BR"),
        ("TW", "zh-Hant-TW", "zh-Hant-TW"),  # already the dominant language: untouched
        ("IN", "hi-IN", "hi-IN"),  # no language above half: the draw stands
        ("CH", "en-CH", "en-CH"),
        ("ZZ", "en-ZZ", "en-ZZ"),  # unknown country: nothing to go on
    ],
)
def test_dominant_language_beats_the_random_draw(country, drawn, expected):
    assert preferred_locale(country, drawn) == expected


def test_us_profile_that_drew_spanish_first_gets_en_us_and_keeps_it(tmp_path):
    assert remembered_locale(tmp_path, "US", "es-US") == "en-US"
    assert remembered_locale(tmp_path, "US", "es-US") == "en-US"
    saved = json.loads((tmp_path / GEO_LOCALE_FILE).read_text(encoding="utf-8"))
    assert saved == {"country": "US", "locale": "en-US"}


def test_profile_keeps_a_locale_picked_before_the_preference_existed(tmp_path):
    (tmp_path / GEO_LOCALE_FILE).write_text(
        json.dumps({"country": "US", "locale": "es-US"}), encoding="utf-8"
    )
    assert remembered_locale(tmp_path, "US", "en-US") == "es-US"


def test_missing_language_data_falls_back_to_the_draw(monkeypatch):
    from chrome_engine import geo

    monkeypatch.setattr(geo, "_language_shares", lambda country: 1 / 0)
    assert preferred_locale("US", "es-US") == "es-US"


def test_new_country_replaces_the_locale(tmp_path):
    remembered_locale(tmp_path, "US", "en-US")
    assert remembered_locale(tmp_path, "VN", "vi-VN") == "vi-VN"
    assert remembered_locale(tmp_path, "VN", "en-VN") == "vi-VN"


def test_unknown_country_is_not_remembered(tmp_path):
    assert remembered_locale(tmp_path, None, "en-US") == "en-US"
    assert not (tmp_path / GEO_LOCALE_FILE).exists()


@pytest.mark.parametrize(
    "content",
    ["{broken", "[]", '{"country": "US", "locale": 5}', '{"country": "US", "locale": "x/../y"}'],
)
def test_unusable_file_is_replaced(tmp_path, content):
    (tmp_path / GEO_LOCALE_FILE).write_text(content, encoding="utf-8")
    assert remembered_locale(tmp_path, "US", "en-US") == "en-US"
    assert remembered_locale(tmp_path, "US", "es-US") == "en-US"


@pytest.mark.parametrize("locale", ["en-US", "zh-Hant-TW", "es-419", "fil-PH"])
def test_real_locales_are_reused(tmp_path, locale):
    remembered_locale(tmp_path, "XX", locale)
    assert remembered_locale(tmp_path, "XX", "en-US") == locale


def test_same_file_name_as_the_app():
    from src.services.browser import fingerprint

    assert fingerprint.GEO_LOCALE_FILE == GEO_LOCALE_FILE
