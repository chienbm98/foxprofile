"""Launch a fingerprint-chromium profile as a Playwright BrowserContext.

    async with ChromeEngine("data/alice", proxy="socks5://u:p@host:1080") as context:
        page = context.pages[0]
        await page.goto("https://example.com")

What the engine adds on top of a bare `launch_persistent_context`:

- a persistent persona (seed, OS, brand, cores) per profile directory;
- proxies with credentials, through a loopback bridge (proxy_bridge.py);
- timezone / locale from the proxy's exit IP unless the persona pins them,
  with the locale kept per profile while the exit IP stays in one country;
- Playwright's automation switches removed where a page can observe them;
- a refusal to present an OS the host cannot fake consistently.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import os
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import fetch
from . import persona as personas
from .geo import ExitGeo, lookup, remembered_locale
from .persona import WINDOWS_TASKBAR
from .proxy_bridge import PeerGuard, ProxyBridge, Upstream
from .release import host_os

# Playwright defaults a page can observe, or that make the browser behave
# unlike a person's Chrome. Everything else Playwright passes is kept, except
# its --disable-features list (see playwright_disabled_features_arg).
IGNORED_DEFAULT_ARGS = (
    "--enable-automation",
    "--disable-popup-blocking",
    "--disable-extensions",
    "--disable-component-extensions-with-background-pages",
    "--disable-default-apps",
    "--disable-back-forward-cache",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-ipc-flooding-protection",
    "--force-color-profile=srgb",
    "--hide-scrollbars",
    "--disable-sync",
    "--no-sandbox",
    # macOS only. Headless gets a bare --use-angle (an empty backend: no GPU, so
    # no WebGL/WebGPU and canvas drawn in software), and every macOS launch gets
    # zoom-for-dsf off, which real Chrome does not and which moves screenX/Y.
    "--use-angle",
    "--enable-use-zoom-for-dsf=false",
)
HEADLESS_SCREEN = (1920, 1080)
# ANGLE backend per host OS for headless, where Playwright would leave the GPU off.
# Only macOS is known to need it; Windows (d3d11) and Linux pick their own.
HEADLESS_ANGLE = {"macos": "metal"}

_FEATURES_ASSIGN = re.compile(
    r"\bdisabledFeatures\s*=\s*(?:\(\s*\w*\s*\)\s*=>\s*|function\s*\(\s*\w*\s*\)\s*\{\s*return\s*)?\["
)
# The switch is built as "--disable-features=" + disabledFeatures[(...)].join(",").
_FEATURES_JOIN = re.compile(
    r"""["']--disable-features=["']\s*\+\s*disabledFeatures\s*(?:\([^)]*\))?\s*\.join\(\s*["'],["']\s*\)"""
)
_STRING = re.compile(r'"([^"\\]*)"|\'([^\'\\]*)\'')
_FEATURE_NAME = re.compile(r"^[A-Za-z0-9_]+$")
# Playwright keeps its chromium switches in a few places across versions: a
# module of its own (<= 1.5x) or bundled into coreBundle.js (newer).
_DRIVER_SOURCES = (
    ("coreBundle.js",),
    ("server", "chromium", "chromiumSwitches.js"),
)


def _array_body(text: str, start: int) -> str | None:
    """The comment-free text between the `[` before `start` and its matching `]`."""
    out: list[str] = []
    depth, i, n = 1, start, len(text)
    while i < n:
        c = text[i]
        if c in "\"'`":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i : j + 1])
            i = j + 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return "".join(out)
        out.append(c)
        i += 1
    return None


def _split_top_level(body: str) -> list[str]:
    parts: list[str] = []
    depth, last, i, n = 0, 0, 0, len(body)
    while i < n:
        c = body[i]
        if c in "\"'`":
            j = i + 1
            while j < n and body[j] != c:
                j += 2 if body[j] == "\\" else 1
            i = j
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(body[last:i])
            last = i + 1
        i += 1
    parts.append(body[last:])
    return [p.strip() for p in parts if p.strip()]


def parse_disabled_features(source: str) -> str | None:
    """Playwright's `--disable-features=...` switch, read from its driver source.

    Handles the list as a plain array, as `(assistantMode) => [...]`, with or
    without `.filter(Boolean)`, and entries such as `assistantMode ? "X" : ""`
    (Playwright's default launch is the false branch). None when the source is
    not in a shape this understands or an entry depends on the environment:
    the caller must then not pretend the switch was removed.
    """
    if not _FEATURES_JOIN.search(source):
        return None
    assign = _FEATURES_ASSIGN.search(source)
    if not assign:
        return None
    body = _array_body(source, assign.end())
    if body is None:
        return None
    names: list[str] = []
    for entry in _split_top_level(body):
        if "process.env" in entry:
            return None
        if "?" in entry:
            # `cond ? A : B`: cond is a launch option that is falsy for us.
            _, _, rest = entry.partition("?")
            _, _, entry = rest.rpartition(":")
            entry = entry.strip()
        literal = _STRING.fullmatch(entry)
        if not literal:
            return None
        name = literal.group(1) if literal.group(1) is not None else literal.group(2)
        if name:
            if not _FEATURE_NAME.match(name):
                return None
            names.append(name)
    if not names:
        return None
    return "--disable-features=" + ",".join(names)


def _driver_lib() -> Path:
    from playwright._impl._driver import compute_driver_executable

    driver = compute_driver_executable()
    cli = Path(driver[-1] if isinstance(driver, tuple) else driver)
    return cli.parent / "lib"


@functools.lru_cache(maxsize=1)
def playwright_disabled_features_arg() -> str | None:
    """Playwright's own --disable-features switch, exactly as it passes it.

    It turns off third-party storage partitioning, HTTPS upgrades, paint
    holding and more, and fingerprint.com calls the result "bad bot
    (chromium_automation)". ignore_default_args only drops exact matches, so
    the string is read from the installed Playwright driver. None when it
    cannot be reproduced; the engine then overrides the switch instead (see
    ChromeEngine._ignored_default_args), and test_engine_unit.py parses the
    installed driver so CI fails when Playwright changes its format again.
    """
    try:
        lib = _driver_lib()
        for parts in _DRIVER_SOURCES:
            path = lib.joinpath(*parts)
            if not path.is_file():
                continue
            found = parse_disabled_features(path.read_text(encoding="utf-8", errors="replace"))
            if found:
                return found
    except Exception:
        return None
    return None


# fingerprint-chromium ignores Chrome's --force-webrtc-ip-handling-policy and it
# does not hide LAN addresses behind mDNS names, so the policy is set through
# the profile's preferences on every launch:
# - behind a proxy, no UDP at all: no candidate can reveal the real IP;
# - without one, only the public address (the one sites already see) and never
#   a LAN address. Fully blocked WebRTC is itself unusual.
WEBRTC_POLICY_PROXY = "disable_non_proxied_udp"
WEBRTC_POLICY_DIRECT = "default_public_interface_only"


def set_webrtc_policy(profile_dir: Path, policy: str) -> None:
    """Write webrtc.ip_handling_policy into the profile's Default/Preferences."""
    path = profile_dir / "Default" / "Preferences"
    try:
        prefs = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(prefs, dict):
            prefs = {}
    except (OSError, ValueError):
        prefs = {}
    webrtc = prefs.get("webrtc")
    if not isinstance(webrtc, dict):
        webrtc = prefs["webrtc"] = {}
    if webrtc.get("ip_handling_policy") == policy:
        return
    webrtc["ip_handling_policy"] = policy
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("Preferences.foxprofile-tmp")
    tmp.write_text(json.dumps(prefs), encoding="utf-8")
    tmp.replace(path)


class EngineError(RuntimeError):
    pass


class EngineNotInstalled(EngineError):
    pass


def default_sandbox() -> bool:
    # Chromium refuses to run sandboxed as root on Linux.
    if sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() == 0:
        return False
    return True


def _px(value: float) -> int:
    return int(round(value))


def display_args(
    persona: personas.Persona, headless: bool | str, host: str | None = None
) -> list[str]:
    """Switches that give the browser the persona's screen.

    Headed Chrome takes its screen from the real monitor and ignores
    --screen-info; only the pixel ratio can be forced (a Mac persona is always
    Retina). Headless is told the whole screen: --screen-info takes physical
    pixels, so a Retina screen is declared at twice its CSS size, together with
    --force-device-scale-factor (without it the CSS screen halves). The work
    area (menu bar, taskbar) is declared too, so availHeight is not the full height.
    """
    display = persona.display
    args: list[str] = []
    if headless is True:
        scale = display.scale if display else 1
        if display:
            width, height, top = display.width, display.height, display.top_inset
            bottom = 0
        else:
            width, height = HEADLESS_SCREEN
            top, bottom = 0, WINDOWS_TASKBAR if persona.platform == "windows" else 0
        spec = f"{{0,0 {_px(width * scale)}x{_px(height * scale)}"
        if top:
            spec += f" workAreaTop={_px(top * scale)}"
        if bottom:
            spec += f" workAreaBottom={_px(bottom * scale)}"
        args += [f"--window-size={width},{height - top - bottom}", f"--screen-info={spec}}}"]
        if scale != 1:
            args.append(f"--force-device-scale-factor={display.scale_arg}")
        angle = HEADLESS_ANGLE.get(host or host_os())
        if angle:
            args.append(f"--use-angle={angle}")
    elif headless == "offscreen":
        args += ["--window-position=-32000,-32000", "--window-size=1600,900"]
    else:
        args.append("--start-maximized")
    if headless is not True and display and display.scale != 1:
        args.append(f"--force-device-scale-factor={display.scale_arg}")
    return args


def build_args(
    persona: personas.Persona,
    proxy_url: str | None = None,
    headless: bool | str = False,
    extra_args: tuple[str, ...] | list[str] = (),
    host: str | None = None,
) -> list[str]:
    """Command-line switches for a launch (Playwright adds its own before these)."""
    args = persona.to_args()
    if proxy_url:
        args.append(f"--proxy-server={proxy_url}")
    args += ["--no-first-run", "--no-default-browser-check", "--hide-crash-restore-bubble"]
    args += display_args(persona, headless, host)
    args += list(extra_args)
    return args


class ChromeEngine:
    """One running fingerprint-chromium profile. Use as an async context manager."""

    def __init__(
        self,
        profile_dir: str | Path,
        *,
        platform: str | None = None,
        persona: personas.Persona | None = None,
        proxy: str | None = None,
        headless: bool | str = False,
        geoip: bool = True,
        timezone: str | None = None,
        locale: str | None = None,
        executable: str | Path | None = None,
        version: str | None = None,
        extra_args: tuple[str, ...] | list[str] = (),
        allow_unsupported: bool = False,
        sandbox: bool | None = None,
        restrict_bridge: bool = True,
    ) -> None:
        if headless not in (True, False, "offscreen"):
            raise ValueError("headless must be True, False or 'offscreen'")
        self.profile_dir = Path(profile_dir)
        self._platform = platform
        self._persona = persona
        self._proxy = proxy
        self.headless = headless
        self.geoip = geoip
        self._timezone = timezone
        self._locale = locale
        self._executable = executable
        self._version = version
        self._extra_args = tuple(extra_args)
        self._allow_unsupported = allow_unsupported
        self.sandbox = default_sandbox() if sandbox is None else sandbox
        # Serve the loopback proxy bridge only to this process and its browser.
        self.restrict_bridge = restrict_bridge

        self.persona: personas.Persona | None = None
        self.geo: ExitGeo | None = None
        self.bridge: ProxyBridge | None = None
        self.args: list[str] = []
        self.warnings: list[str] = []
        self._features_overridden = False
        self.crashes: list[str] = []
        self.context: Any = None
        self._playwright: Any = None

    # --- lifecycle --------------------------------------------------------

    async def __aenter__(self) -> Any:
        return await self.start()

    async def __aexit__(self, *exc: object) -> None:
        await self.stop()

    async def start(self) -> Any:
        if self.context is not None or self.bridge is not None:
            raise EngineError("The engine is already running; stop() it first")
        try:
            return await self._start()
        except BaseException:
            await self.stop()
            raise

    async def _start(self) -> Any:
        executable = self._resolve_executable()
        persona = self._resolve_persona()

        upstream = Upstream.parse(self._proxy) if self._proxy else None
        if upstream:
            guard = PeerGuard() if self.restrict_bridge else None
            self.bridge = await ProxyBridge(upstream, guard=guard).start()
            if self.bridge.guard_error:
                self.warnings.append(
                    "The proxy bridge could not check who connects to it "
                    f"({self.bridge.guard_error}); other programs on this machine can use "
                    "the profile's proxy while it is open"
                )

        if upstream and self.geoip and not (persona.timezone and persona.locale):
            self.geo = await self._lookup_geo()
            if not persona.locale:
                locale = remembered_locale(self.profile_dir, self.geo.country, self.geo.locale)
                self.geo = replace(self.geo, locale=locale)
            persona = persona.with_geo(self.geo.timezone, self.geo.locale)
        self.persona = persona

        self.args = build_args(
            persona,
            proxy_url=self.bridge.url if self.bridge else None,
            headless=self.headless,
            extra_args=self._extra_args,
        )

        ignored = self._ignored_default_args()
        if self._features_overridden:
            # Chromium keeps the last value of a repeated switch and Playwright's
            # own come first, so an empty list replaces Playwright's.
            self.args.append("--disable-features=")

        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        set_webrtc_policy(
            self.profile_dir, WEBRTC_POLICY_PROXY if self.bridge else WEBRTC_POLICY_DIRECT
        )
        self.context = await self._playwright.chromium.launch_persistent_context(
            str(self.profile_dir),
            executable_path=str(executable),
            headless=self.headless is True,
            args=self.args,
            ignore_default_args=ignored,
            no_viewport=True,
            chromium_sandbox=self.sandbox,
            accept_downloads=True,
        )
        if self.geo and self.geo.latitude is not None and self.geo.longitude is not None:
            # Only the position is emulated; sites still have to ask for permission.
            await self.context.set_geolocation(
                {"latitude": self.geo.latitude, "longitude": self.geo.longitude, "accuracy": 50}
            )
        for page in self.context.pages:
            self._watch(page)
        self.context.on("page", self._watch)
        return self.context

    async def stop(self) -> None:
        if self.context is not None:
            with contextlib.suppress(Exception):
                await self.context.close()
            self.context = None
        if self._playwright is not None:
            with contextlib.suppress(Exception):
                await self._playwright.stop()
            self._playwright = None
        if self.bridge is not None:
            await self.bridge.stop()
            self.bridge = None

    # --- helpers ----------------------------------------------------------

    def _resolve_executable(self) -> Path:
        if self._executable:
            path = Path(self._executable)
            if not path.is_file():
                raise EngineNotInstalled(f"Browser executable not found: {path}")
            return path
        installed = fetch.installed_executable(self._version)
        if not installed:
            raise EngineNotInstalled(
                "fingerprint-chromium is not installed; run: python -m chrome_engine fetch"
            )
        return installed

    def _resolve_persona(self) -> personas.Persona:
        if self._persona is not None:
            pinned = {
                k: v or None
                for k, v in (("timezone", self._timezone), ("locale", self._locale))
                if v is not None
            }
            persona = replace(self._persona, **pinned)
        else:
            persona = personas.load_or_create(
                self.profile_dir,
                self._platform or host_os(),
                timezone=self._timezone,
                locale=self._locale,
            )
        level, reason = personas.compatibility(host_os(), persona.platform)
        if level == personas.UNSUPPORTED and not self._allow_unsupported:
            raise EngineError(
                f"A {persona.platform} persona cannot be presented consistently on a "
                f"{host_os()} host: {reason}"
            )
        if level != personas.OK:
            self.warnings.append(f"{persona.platform} persona on {host_os()}: {reason}")
        return persona

    async def _lookup_geo(self) -> ExitGeo:
        assert self.bridge is not None
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, lookup, self.bridge.url)
        except Exception as e:
            # Launching anyway would show the host's timezone behind the proxy.
            raise EngineError(
                f"Could not place the proxy's exit IP ({type(e).__name__}: {e}); "
                "pin a timezone and locale or pass geoip=False"
            ) from e

    def _ignored_default_args(self) -> list[str]:
        ignored = list(IGNORED_DEFAULT_ARGS)
        features = playwright_disabled_features_arg()
        if features:
            ignored.append(features)
        else:
            # Never launch with Playwright's list: it turns off third-party storage
            # partitioning and HTTPS upgrades and gets the browser called a bot.
            self._features_overridden = True
            self.warnings.append(
                "Could not read Playwright's --disable-features list from its driver "
                "(its format changed); replacing it with an empty one instead. "
                "Pin Playwright to a version the engine understands."
            )
        return ignored

    def _watch(self, page: Any) -> None:
        page.on("crash", lambda p: self.crashes.append(p.url))
