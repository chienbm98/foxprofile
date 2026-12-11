"""probe.check against hand-built fingerprints."""

import copy
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from chrome_engine import probe
from chrome_engine.persona import Persona

PERSONA = Persona(
    seed=9,
    platform="windows",
    platform_version="19.0.0",
    brand="Chrome",
    hardware_concurrency=8,
    timezone="Asia/Ho_Chi_Minh",
    locale="vi-VN",
)
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36"
)


def _offset(name):
    return -int(
        datetime.now(timezone.utc).astimezone(ZoneInfo(name)).utcoffset().total_seconds() // 60
    )


def good_fp():
    identity = {
        "userAgent": UA,
        "platform": "Win32",
        "languages": ["vi-VN", "vi", "en-US", "en"],
        "hardwareConcurrency": 8,
        "deviceMemory": 8,
        "timezone": "Asia/Saigon",
        "webdriver": False,
    }
    return {
        "main": dict(identity),
        "worker": dict(identity),
        "iframe": dict(identity),
        "serviceWorker": {**identity, "webdriver": None},
        "sharedWorker": {**identity, "webdriver": None},
        "uaData": {
            "platform": "Windows",
            "platformVersion": "19.0.0",
            "brands": [{"brand": "Chromium"}, {"brand": "Google Chrome"}, {"brand": "Not/A)Brand"}],
        },
        "headers": {
            "user-agent": UA,
            "sec-ch-ua-platform": '"Windows"',
            "sec-ch-ua": '"Chromium";v="148", "Google Chrome";v="148"',
            "accept-language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
        },
        "webgl": {
            "vendor": "Google Inc. (Intel)",
            "renderer": "ANGLE (Intel, Iris Xe Direct3D11 vs_5_0 ps_5_0, D3D11)",
        },
        "cdpDetected": False,
        "webrtcCandidates": [],
        "screen": {"width": 1920, "height": 1080},
        "window": {"innerWidth": 1900},
        "scrollbarWidth": 15,
        "timezoneOffset": _offset("Asia/Ho_Chi_Minh"),
    }


def codes(fp, persona=PERSONA):
    return {i.code for i in probe.check(persona, fp)}


def test_coherent_fingerprint_has_no_issues():
    assert probe.check(PERSONA, good_fp()) == []


def _set(fp, path, value):
    target = fp
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value


@pytest.mark.parametrize(
    ("path", "value", "code"),
    [
        (("main", "userAgent"), UA.replace("Windows NT 10.0", "X11; Linux x86_64"), "ua_os"),
        (("main", "platform"), "MacIntel", "navigator_platform"),
        (("main", "hardwareConcurrency"), 32, "hardware_concurrency"),
        (("main", "webdriver"), True, "webdriver"),
        (("main", "timezone"), "Europe/Berlin", "timezone"),
        (("timezoneOffset",), 0, "timezone_offset"),
        (("main", "languages"), ["en-US"], "language"),
        (("worker", "platform"), "Linux x86_64", "worker_platform"),
        (("worker", "hardwareConcurrency"), 4, "worker_hardwareConcurrency"),
        (("iframe", "userAgent"), "HeadlessChrome", "iframe_userAgent"),
        (("worker",), {"error": "timeout"}, "worker_error"),
        (("serviceWorker", "hardwareConcurrency"), 12, "serviceWorker_hardwareConcurrency"),
        (("serviceWorker", "timezone"), "UTC", "serviceWorker_timezone"),
        (("sharedWorker", "languages"), ["en-US"], "sharedWorker_languages"),
        (("sharedWorker",), {"error": "SecurityError"}, "sharedWorker_error"),
        (("uaData", "platform"), "Linux", "uadata_platform"),
        (("uaData", "platformVersion"), "10.0.0", "uadata_platform_version"),
        (("uaData", "brands"), [{"brand": "Chromium"}], "brand"),
        (("headers", "user-agent"), "curl/8", "header_user_agent"),
        (("headers", "sec-ch-ua-platform"), '"Linux"', "header_platform"),
        (("headers", "sec-ch-ua"), '"Chromium";v="148"', "header_brand"),
        (("headers", "accept-language"), "en-US", "header_language"),
        (("webgl", "renderer"), "ANGLE (Apple, ANGLE Metal Renderer: Apple M2)", "webgl_renderer"),
        (("webgl",), {"error": "no context"}, "webgl_unavailable"),
        (("cdpDetected",), True, "cdp_runtime"),
        (
            ("webrtcCandidates",),
            ["candidate:1 1 udp 2122260223 192.168.1.20 54321 typ host"],
            "webrtc_ip",
        ),
        (("screen",), {"width": 800, "height": 600}, "screen_default"),
        (("window", "innerWidth"), 2560, "screen_window"),
        (("scrollbarWidth",), 0, "scrollbar_width"),
    ],
)
def test_each_mismatch_is_reported(path, value, code):
    fp = copy.deepcopy(good_fp())
    _set(fp, path, value)
    assert code in codes(fp)


def test_headless_user_agent():
    fp = good_fp()
    fp["main"]["userAgent"] = fp["main"]["userAgent"].replace("Chrome/", "HeadlessChrome/")
    assert "ua_headless" in codes(fp)


def test_mdns_candidates_are_not_leaks():
    fp = good_fp()
    fp["webrtcCandidates"] = ["candidate:1 1 udp 2122260223 3f9a.local 54321 typ host"]
    assert "webrtc_ip" not in codes(fp)


def test_macos_scrollbars_may_be_overlay():
    persona = Persona(seed=1, platform="macos", platform_version="15.6.1")
    fp = good_fp()
    fp["scrollbarWidth"] = 0
    assert "scrollbar_width" not in codes(fp, persona)


def test_unpinned_persona_skips_geo_checks():
    persona = Persona(seed=9, platform="windows", platform_version="19.0.0", hardware_concurrency=8)
    fp = good_fp()
    fp["main"]["timezone"] = "America/New_York"
    fp["timezoneOffset"] = 300
    assert not {"timezone", "timezone_offset", "language", "header_language"} & codes(fp, persona)


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Asia/Saigon", "Asia/Ho_Chi_Minh", True),
        ("Asia/Calcutta", "Asia/Kolkata", True),
        ("Europe/Kiev", "Europe/Kyiv", True),
        ("Europe/Paris", "Europe/Berlin", True),  # same rules all year
        ("Europe/London", "Europe/Paris", False),
        ("America/New_York", "America/Phoenix", False),
        ("Not/AZone", "UTC", False),
    ],
)
def test_same_timezone(a, b, same):
    assert probe.same_timezone(a, b) is same


def test_same_timezone_when_legacy_name_missing(monkeypatch):
    """Newer Linux tz databases drop legacy names like Asia/Saigon, so
    ZoneInfo(<legacy>) raises there. The alias canonicalisation must still
    report the zones as equal without ever constructing the legacy name."""
    import zoneinfo

    real = zoneinfo.ZoneInfo
    dropped = {"Asia/Saigon", "Asia/Calcutta", "Europe/Kiev"}

    def fake_zoneinfo(name, *args, **kwargs):
        if name in dropped:
            raise zoneinfo.ZoneInfoNotFoundError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(zoneinfo, "ZoneInfo", fake_zoneinfo)
    assert probe.same_timezone("Asia/Saigon", "Asia/Ho_Chi_Minh") is True
    assert probe.same_timezone("Asia/Calcutta", "Asia/Kolkata") is True
    assert probe.same_timezone("Europe/Kiev", "Europe/Kyiv") is True
    assert probe.same_timezone("Not/AZone", "UTC") is False


@pytest.mark.parametrize(
    ("renderer", "platform", "ok"),
    [
        (
            "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)",
            "windows",
            True,
        ),
        ("ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)", "macos", True),
        ("ANGLE (Intel, Mesa Intel(R) UHD Graphics 620 (KBL GT2), OpenGL 4.6)", "linux", True),
        (
            "ANGLE (NVIDIA, NVIDIA GeForce GTX 1660 SUPER Direct3D11 vs_5_0 ps_5_0, D3D11)",
            "linux",
            False,
        ),
        ("ANGLE (Apple, ANGLE Metal Renderer: Apple M1)", "windows", False),
    ],
)
def test_webgl_platform_match(renderer, platform, ok):
    assert probe._webgl_matches(platform, renderer) is ok


def test_chrome_major():
    assert probe.chrome_major(good_fp()) == 148
    assert probe.chrome_major({}) is None


# --- known limits: warnings, not errors ---------------------------------------------


def with_limits(fp, **values):
    """good_fp() plus the extra readings collect() takes (all coherent by default)."""
    fp = copy.deepcopy(fp)
    fp.update(
        {
            "measureText": 150.2,
            "webgpu": {"vendor": "intel", "architecture": "gen-12lp"},
            "voices": ["Microsoft David - English (United States)", "Microsoft Zira"],
            "fonts": ["Segoe UI", "Calibri", "Consolas", "Tahoma"],
            "widevine": True,
        }
    )
    fp["screen"] = {**fp["screen"], "availHeight": 1040, "availTop": 0, "dpr": 1}
    fp.update(values)
    return fp


def limits(fp, persona=PERSONA):
    return {i.code: i for i in probe.check(persona, fp) if i.severity == probe.WARNING}


def test_coherent_fingerprint_with_every_reading_has_nothing_to_report():
    assert probe.check(PERSONA, with_limits(good_fp())) == []


def test_issue_severity_and_helpers():
    err = probe.Issue("a", "x")
    warn = probe.Issue("b", "y", probe.WARNING)
    assert (err.severity, str(err)) == ("error", "a: x")
    assert str(warn) == "warning b: y"
    assert probe.errors([err, warn]) == [err]
    assert probe.warnings([err, warn]) == [warn]


@pytest.mark.parametrize("width", [0, -0.0005, 0.3])
def test_measure_text_near_zero_is_a_warning(width):
    found = limits(with_limits(good_fp(), measureText=width))
    assert set(found) == {"measure_text"}
    assert "fingerprint-chromium" in found["measure_text"].detail


def test_measure_text_of_a_real_width_is_fine():
    assert "measure_text" not in limits(with_limits(good_fp(), measureText=95.6))


@pytest.mark.parametrize(
    ("webgpu", "code"),
    [
        ({"vendor": "apple", "architecture": "metal-3"}, "webgpu_vendor"),
        ({"unavailable": True}, "webgpu_unavailable"),
        ({"error": "TypeError: no gpu"}, "webgpu_unavailable"),
    ],
)
def test_webgpu_that_gives_the_host_away(webgpu, code):
    assert set(limits(with_limits(good_fp(), webgpu=webgpu))) == {code}


def test_webgpu_vendor_fits_the_persona_os():
    mac = Persona(seed=1, platform="macos", platform_version="15.6.1")
    ok = with_limits(good_fp(), webgpu={"vendor": "apple", "architecture": "metal-3"})
    ok.update(voices=["Samantha"], fonts=["Helvetica Neue", "Menlo", "Lucida Grande"])
    assert limits(ok, mac) == {}
    bad = {**ok, "webgpu": {"vendor": "nvidia", "architecture": "ada"}}
    assert set(limits(bad, mac)) == {"webgpu_vendor"}


def test_windows_persona_with_the_hosts_speech_voices():
    found = limits(with_limits(good_fp(), voices=["Samantha", "Alex", "Daniel"]))
    assert set(found) == {"speech_voices"}


def test_macos_persona_with_windows_voices():
    mac = Persona(seed=1, platform="macos", platform_version="15.6.1")
    fp = with_limits(
        good_fp(),
        webgpu={"vendor": "apple", "architecture": "metal-3"},
        fonts=["Helvetica Neue", "Menlo", "Lucida Grande"],
        voices=["Microsoft David - English (United States)"],
    )
    assert set(limits(fp, mac)) == {"speech_voices"}


def test_no_voices_is_not_reported():
    assert limits(with_limits(good_fp(), voices=[])) == {}
    assert limits(with_limits(good_fp(), voices=None)) == {}


def test_windows_persona_with_mac_fonts():
    fonts = ["Calibri", "Helvetica Neue", "Menlo", "Tahoma"]
    found = limits(with_limits(good_fp(), fonts=fonts))
    assert set(found) == {"fonts_missing", "fonts_foreign"}
    assert "Segoe UI" in found["fonts_missing"].detail
    assert "Helvetica Neue" in found["fonts_foreign"].detail


def test_macos_persona_with_windows_fonts():
    mac = Persona(seed=1, platform="macos", platform_version="15.6.1")
    fp = with_limits(
        good_fp(),
        webgpu={"vendor": "apple", "architecture": "metal-3"},
        voices=["Samantha"],
        fonts=["Helvetica Neue", "Segoe UI", "Calibri"],
    )
    found = limits(fp, mac)
    assert set(found) == {"fonts_missing", "fonts_foreign"}
    assert "Menlo" in found["fonts_missing"].detail
    assert "Segoe UI" in found["fonts_foreign"].detail


def test_linux_persona_is_not_judged_on_fonts_voices_or_gpu():
    linux = Persona(seed=1, platform="linux", platform_version="6.8.0")
    fp = with_limits(
        good_fp(), fonts=[], voices=["Samantha"], webgpu={"vendor": "apple", "architecture": "x"}
    )
    assert limits(fp, linux) == {}


def test_missing_widevine_is_a_warning():
    assert set(limits(with_limits(good_fp(), widevine=False))) == {"widevine"}


def test_full_height_work_area_is_a_warning():
    fp = with_limits(good_fp())
    fp["screen"] = {**fp["screen"], "availHeight": 1080, "availTop": 0}
    assert set(limits(fp)) == {"screen_avail"}
    fp["screen"]["availTop"] = 25  # a menu bar at the top is a work area
    assert limits(fp) == {}


def test_readings_that_were_not_collected_are_skipped():
    """check() takes hand-built or older fingerprints: absent is not wrong."""
    assert probe.check(PERSONA, good_fp()) == []


def test_pixel_ratio_must_match_the_persona_screen():
    mac = Persona(seed=1, platform="macos", platform_version="15.6.1")  # Retina from the seed
    fp = good_fp()
    fp["screen"] = {**fp["screen"], "dpr": 1}
    assert "device_pixel_ratio" in codes(fp, mac)
    fp["screen"]["dpr"] = 2
    assert "device_pixel_ratio" not in codes(fp, mac)
    # A Windows persona has no pixel ratio to keep.
    assert "device_pixel_ratio" not in codes(fp, PERSONA)


def test_known_limits_never_count_as_errors():
    fp = with_limits(
        good_fp(),
        measureText=0,
        widevine=False,
        voices=["Samantha"],
        webgpu={"vendor": "apple", "architecture": "metal-3"},
        fonts=[],
    )
    assert probe.errors(probe.check(PERSONA, fp)) == []
    assert len(probe.warnings(probe.check(PERSONA, fp))) >= 5
