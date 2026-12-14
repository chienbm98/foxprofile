"""Engine behaviour that needs no browser."""

import asyncio
import json
from dataclasses import replace

import pytest

from chrome_engine import engine as engine_mod
from chrome_engine.engine import (
    IGNORED_DEFAULT_ARGS,
    ChromeEngine,
    EngineError,
    EngineNotInstalled,
    build_args,
)
from chrome_engine.persona import Persona

P = Persona(seed=5, platform="windows", platform_version="15.0.0", hardware_concurrency=8)
MAC = Persona(seed=5, platform="macos", platform_version="15.6.1", hardware_concurrency=8)


def test_build_args_headed():
    args = build_args(P)
    assert args[:5] == P.to_args()
    assert "--start-maximized" in args
    assert not any(a.startswith("--disable-features") for a in args)
    assert not any(a.startswith("--proxy-server") for a in args)


def _value(args, prefix):
    found = [a for a in args if a.startswith(prefix)]
    assert len(found) == 1, found
    return found[0]


def test_build_args_headless_sets_a_real_screen():
    args = build_args(P, headless=True, host="windows")
    # 1920x1080 with the Windows taskbar (40px) off the work area.
    assert "--window-size=1920,1040" in args
    assert "--screen-info={0,0 1920x1080 workAreaBottom=40}" in args
    assert "--start-maximized" not in args
    assert not any(a.startswith("--force-device-scale-factor") for a in args)
    assert not any(a.startswith("--use-angle") for a in args)


def test_linux_headless_screen_has_no_work_area():
    linux = Persona(seed=5, platform="linux", platform_version="6.8.0")
    args = build_args(linux, headless=True, host="linux")
    assert "--window-size=1920,1080" in args
    assert "--screen-info={0,0 1920x1080}" in args


def test_macos_headless_is_retina_with_a_menu_bar():
    p = replace(MAC, screen_width=1512, screen_height=982, screen_top_inset=37)
    args = build_args(p, headless=True, host="macos")
    # --screen-info takes physical pixels: twice the CSS size, work area included.
    assert "--screen-info={0,0 3024x1964 workAreaTop=74}" in args
    assert "--window-size=1512,945" in args
    assert "--force-device-scale-factor=2" in args
    assert "--use-angle=metal" in args


def test_macos_headed_only_forces_the_pixel_ratio():
    args = build_args(MAC, headless=False, host="macos")
    assert "--force-device-scale-factor=2" in args
    assert "--start-maximized" in args
    assert not any(a.startswith(("--screen-info", "--window-size", "--use-angle")) for a in args)


def test_macos_offscreen_keeps_its_window_and_pixel_ratio():
    args = build_args(MAC, headless="offscreen", host="macos")
    assert "--window-position=-32000,-32000" in args
    assert "--force-device-scale-factor=2" in args


def test_angle_backend_is_only_set_for_macos_hosts():
    # A macOS persona on a Windows host is rendered by Direct3D, not Metal.
    assert not any(
        a.startswith("--use-angle") for a in build_args(MAC, headless=True, host="windows")
    )
    assert "--use-angle=metal" in build_args(P, headless=True, host="macos")


def test_old_macos_persona_gets_a_screen_from_its_seed():
    """A persona saved before the screen fields existed still gets a Retina screen."""
    args = build_args(MAC, headless=True, host="macos")
    _value(args, "--screen-info={0,0 ")
    assert "--force-device-scale-factor=2" in args
    assert build_args(MAC, headless=True, host="macos") == args


def test_build_args_offscreen():
    args = build_args(P, headless="offscreen")
    assert "--window-position=-32000,-32000" in args


def test_build_args_proxy_and_extra_come_last():
    args = build_args(P, proxy_url="http://127.0.0.1:5555", extra_args=["--foo"])
    assert "--proxy-server=http://127.0.0.1:5555" in args
    assert args[-1] == "--foo"


def test_playwright_feature_switch_is_found():
    """Reads the installed Playwright driver, no browser: a new Playwright that
    changes how it declares the list turns CI red here instead of leaking the
    switch to every site."""
    switch = engine_mod.playwright_disabled_features_arg()
    assert switch is not None, "update parse_disabled_features for this Playwright version"
    assert switch.startswith("--disable-features=")
    assert "ThirdPartyStoragePartitioning" in switch
    assert " " not in switch and '"' not in switch
    # It is the whole switch: what Playwright builds is "--disable-features=" + the names.
    names = switch.split("=", 1)[1].split(",")
    assert len(names) >= 8 and all(n.isidentifier() for n in names)


def test_installed_driver_still_builds_the_switch_from_the_parsed_list():
    from pathlib import Path

    lib = engine_mod._driver_lib()
    sources = [
        lib.joinpath(*parts)
        for parts in engine_mod._DRIVER_SOURCES
        if lib.joinpath(*parts).is_file()
    ]
    assert sources, f"no Playwright switches source under {lib}"
    assert any(
        engine_mod.parse_disabled_features(Path(p).read_text("utf-8", "replace")) for p in sources
    )


PLAYWRIGHT_1_53 = """
const disabledFeatures = (assistantMode) => [
  // See https://github.com/microsoft/playwright/pull/10380
  "AcceptCHFrame",
  // an apostrophe in a comment: it's fine
  "HttpsUpgrades",
  /* block comment with a `backtick */
  "Translate",
  assistantMode ? "AutomationControlled" : ""
].filter(Boolean);
const chromiumSwitches = (assistantMode) => [
  "--disable-features=" + disabledFeatures(assistantMode).join(","),
].filter(Boolean);
"""
PLAYWRIGHT_1_62 = """
    disabledFeatures = [
      // See https://github.com/microsoft/playwright/issues/14047
      "AvoidUnnecessaryBeforeUnloadCheckSync",
      "HttpsUpgrades",
      // Chromium 149 rejects re-applying the `origin` header on a redirect
      "BlockOriginHeaderModificationOnRedirect",
      "Translate"
    ].filter(Boolean);
    chromiumSwitches = (options) => [
      "--disable-features=" + disabledFeatures.join(","),
    ].filter(Boolean);
"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (PLAYWRIGHT_1_53, "--disable-features=AcceptCHFrame,HttpsUpgrades,Translate"),
        (
            PLAYWRIGHT_1_62,
            "--disable-features=AvoidUnnecessaryBeforeUnloadCheckSync,HttpsUpgrades,"
            "BlockOriginHeaderModificationOnRedirect,Translate",
        ),
        # the list without .filter(Boolean), with single quotes and a function body
        (
            "const disabledFeatures = function (x) { return ['A', 'B']; };"
            " a = '--disable-features=' + disabledFeatures(x).join(',');",
            "--disable-features=A,B",
        ),
    ],
)
def test_parse_disabled_features_formats(source, expected):
    assert engine_mod.parse_disabled_features(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "",
        "nothing here",
        # list found but the switch is no longer built from it
        'const disabledFeatures = ["A"]; x = "--disable-features=B";',
        # an entry that depends on the environment cannot be reproduced
        'const disabledFeatures = ["A", process.env.X ? "B" : ""];'
        ' y = "--disable-features=" + disabledFeatures.join(",");',
        # an entry that is not a plain literal
        'const disabledFeatures = ["A", someFunction()];'
        ' y = "--disable-features=" + disabledFeatures.join(",");',
        # empty list
        'const disabledFeatures = [];  y = "--disable-features=" + disabledFeatures.join(",");',
    ],
)
def test_parse_disabled_features_refuses_what_it_cannot_reproduce(source):
    assert engine_mod.parse_disabled_features(source) is None


def test_ignored_args_include_playwright_features(tmp_path):
    ignored = ChromeEngine(tmp_path)._ignored_default_args()
    assert engine_mod.playwright_disabled_features_arg() in ignored


def test_unparseable_playwright_features_are_overridden_not_left_in(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_mod, "playwright_disabled_features_arg", lambda: None)
    eng = ChromeEngine(tmp_path)
    assert eng._ignored_default_args() == list(IGNORED_DEFAULT_ARGS)
    assert eng._features_overridden
    assert "--disable-features list" in eng.warnings[0]


def test_override_switch_is_added_last(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_mod, "playwright_disabled_features_arg", lambda: None)
    eng = ChromeEngine(tmp_path / "p", executable=__file__, persona=P, extra_args=["--foo"])
    _start_until_browser(eng, monkeypatch)
    # Chromium keeps the last of a repeated switch, and Playwright's come before ours.
    assert eng.args[-1] == "--disable-features="


def test_no_override_when_the_list_is_removed(tmp_path, monkeypatch):
    eng = ChromeEngine(tmp_path / "p", executable=__file__, persona=P)
    _start_until_browser(eng, monkeypatch)
    assert not any(a.startswith("--disable-features") for a in eng.args)


def test_ignored_defaults_cover_page_visible_switches():
    for switch in (
        "--enable-automation",
        "--disable-popup-blocking",
        "--hide-scrollbars",
        "--force-color-profile=srgb",
        "--disable-back-forward-cache",
        "--no-sandbox",
        # macOS: the empty ANGLE backend that turns the headless GPU off
        "--use-angle",
        "--enable-use-zoom-for-dsf=false",
    ):
        assert switch in IGNORED_DEFAULT_ARGS


def test_headless_value_is_validated(tmp_path):
    with pytest.raises(ValueError):
        ChromeEngine(tmp_path, headless="virtual")


def test_missing_executable(tmp_path):
    eng = ChromeEngine(tmp_path, executable=tmp_path / "nope.exe")
    with pytest.raises(EngineNotInstalled):
        asyncio.run(eng.start())


def test_not_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_mod.fetch, "installed_executable", lambda v=None: None)
    with pytest.raises(EngineNotInstalled, match="python -m chrome_engine fetch"):
        asyncio.run(ChromeEngine(tmp_path).start())


def _resolve(tmp_path, monkeypatch, host, **kwargs):
    monkeypatch.setattr(engine_mod, "host_os", lambda: host)
    eng = ChromeEngine(tmp_path, **kwargs)
    return eng, eng._resolve_persona()


def test_unsupported_persona_is_refused(tmp_path, monkeypatch):
    with pytest.raises(EngineError, match="cannot be presented consistently"):
        _resolve(tmp_path, monkeypatch, "windows", platform="linux")


def test_unsupported_persona_can_be_forced(tmp_path, monkeypatch):
    eng, persona = _resolve(
        tmp_path, monkeypatch, "windows", platform="linux", allow_unsupported=True
    )
    assert persona.platform == "linux"
    assert eng.warnings


def test_cross_os_persona_warns(tmp_path, monkeypatch):
    eng, persona = _resolve(tmp_path, monkeypatch, "windows", platform="macos")
    assert persona.platform == "macos"
    assert "fonts" in eng.warnings[0]


def test_platform_defaults_to_host(tmp_path, monkeypatch):
    eng, persona = _resolve(tmp_path, monkeypatch, "linux")
    assert persona.platform == "linux"
    assert eng.warnings == []


def test_explicit_persona_with_pins(tmp_path, monkeypatch):
    eng, persona = _resolve(
        tmp_path, monkeypatch, "windows", persona=P, timezone="Asia/Tokyo", locale="ja-JP"
    )
    assert (persona.seed, persona.timezone, persona.locale) == (5, "Asia/Tokyo", "ja-JP")


def test_saved_persona_is_reused(tmp_path, monkeypatch):
    _, first = _resolve(tmp_path, monkeypatch, "windows")
    _, second = _resolve(tmp_path, monkeypatch, "windows")
    assert first == second


def test_geo_failure_behind_a_proxy_refuses_to_launch(tmp_path, monkeypatch):
    """Launching anyway would show the host's timezone through the proxy."""

    def boom(url):
        raise OSError("no route")

    monkeypatch.setattr(engine_mod, "lookup", boom)
    exe = tmp_path / "chrome.exe"
    exe.write_bytes(b"")
    eng = ChromeEngine(tmp_path / "p", executable=exe, proxy="http://u:p@127.0.0.1:9")
    with pytest.raises(EngineError, match="exit IP"):
        asyncio.run(eng.start())
    # start() cleaned up the bridge it had opened.
    assert eng.bridge is None


def test_geo_is_skipped_when_pinned(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_mod, "lookup", lambda url: pytest.fail("looked up"))
    eng = ChromeEngine(
        tmp_path / "p",
        executable=__file__,
        proxy="http://127.0.0.1:9",
        timezone="Europe/Paris",
        locale="fr-FR",
    )

    import playwright.async_api as pw

    class Fake:
        async def start(self):
            raise RuntimeError("stop before the browser")

    monkeypatch.setattr(pw, "async_playwright", lambda: Fake())
    with pytest.raises(RuntimeError, match="stop before the browser"):
        asyncio.run(eng.start())
    assert eng.persona.timezone == "Europe/Paris"
    assert eng.geo is None
    assert "--timezone=Europe/Paris" in eng.args
    assert any(a.startswith("--proxy-server=http://127.0.0.1:") for a in eng.args)


def test_webrtc_policy_on_a_fresh_profile(tmp_path):
    engine_mod.set_webrtc_policy(tmp_path, engine_mod.WEBRTC_POLICY_PROXY)
    prefs = json.loads((tmp_path / "Default" / "Preferences").read_text("utf-8"))
    assert prefs == {"webrtc": {"ip_handling_policy": "disable_non_proxied_udp"}}


def test_webrtc_policy_keeps_other_preferences(tmp_path):
    path = tmp_path / "Default" / "Preferences"
    path.parent.mkdir()
    path.write_text(
        json.dumps({"profile": {"name": "x"}, "webrtc": {"multiple_routes_enabled": False}})
    )
    engine_mod.set_webrtc_policy(tmp_path, engine_mod.WEBRTC_POLICY_DIRECT)
    prefs = json.loads(path.read_text("utf-8"))
    assert prefs["profile"] == {"name": "x"}
    assert prefs["webrtc"] == {
        "multiple_routes_enabled": False,
        "ip_handling_policy": "default_public_interface_only",
    }
    assert not list(path.parent.glob("*tmp*"))


def test_webrtc_policy_replaces_a_corrupt_file(tmp_path):
    path = tmp_path / "Default" / "Preferences"
    path.parent.mkdir()
    path.write_text("{broken")
    engine_mod.set_webrtc_policy(tmp_path, engine_mod.WEBRTC_POLICY_PROXY)
    assert (
        json.loads(path.read_text("utf-8"))["webrtc"]["ip_handling_policy"]
        == "disable_non_proxied_udp"
    )


def test_webrtc_policy_switches_with_the_proxy(tmp_path):
    engine_mod.set_webrtc_policy(tmp_path, engine_mod.WEBRTC_POLICY_PROXY)
    engine_mod.set_webrtc_policy(tmp_path, engine_mod.WEBRTC_POLICY_DIRECT)
    prefs = json.loads((tmp_path / "Default" / "Preferences").read_text("utf-8"))
    assert prefs["webrtc"]["ip_handling_policy"] == "default_public_interface_only"


def test_start_twice_is_refused(tmp_path):
    eng = ChromeEngine(tmp_path)
    eng.context = object()
    with pytest.raises(EngineError, match="already running"):
        asyncio.run(eng.start())


def test_runner_installs_the_engine_on_first_launch(monkeypatch, capsys):
    import asyncio

    from chrome_engine import fetch, runner

    installed = []
    monkeypatch.setattr(
        fetch, "installed_executable", lambda *a, **k: installed[0] if installed else None
    )

    def fake_install(progress=None):
        for done in (0, 50, 100, 100, 100):
            progress(done, 100)
        installed.append("chrome")
        return "chrome"

    monkeypatch.setattr(fetch, "install", fake_install)
    asyncio.run(runner.ensure_installed())
    out = capsys.readouterr().out
    assert "downloading it once" in out
    assert out.count("Downloading Chrome engine: 100%") == 1
    assert "Chrome engine installed" in out

    # Already installed: nothing is printed or downloaded.
    asyncio.run(runner.ensure_installed())
    assert capsys.readouterr().out == ""


def _start_until_browser(eng, monkeypatch):
    import playwright.async_api as pw

    class Fake:
        async def start(self):
            raise RuntimeError("stop before the browser")

    monkeypatch.setattr(pw, "async_playwright", lambda: Fake())
    with pytest.raises(RuntimeError, match="stop before the browser"):
        asyncio.run(eng.start())


def test_geo_locale_is_kept_across_launches(tmp_path, monkeypatch):
    from chrome_engine.geo import ExitGeo

    # India has no dominant language, so the first draw stands and is then kept.
    picks = iter(["hi-IN", "en-IN"])
    monkeypatch.setattr(
        engine_mod,
        "lookup",
        lambda url: ExitGeo("203.0.113.5", "Asia/Kolkata", next(picks), country="IN"),
    )
    locales = []
    for _ in range(2):
        eng = ChromeEngine(tmp_path / "p", executable=__file__, proxy="http://127.0.0.1:9")
        _start_until_browser(eng, monkeypatch)
        locales.append(eng.persona.locale)
    assert locales == ["hi-IN", "hi-IN"]
    assert "--lang=hi-IN" in eng.args


def test_us_exit_ip_gets_en_us_even_when_the_draw_says_spanish(tmp_path, monkeypatch):
    from chrome_engine.geo import ExitGeo

    monkeypatch.setattr(
        engine_mod,
        "lookup",
        lambda url: ExitGeo("203.0.113.5", "America/Chicago", "es-US", country="US"),
    )
    eng = ChromeEngine(tmp_path / "p", executable=__file__, proxy="http://127.0.0.1:9")
    _start_until_browser(eng, monkeypatch)
    assert eng.persona.locale == "en-US"
    assert "--lang=en-US" in eng.args
