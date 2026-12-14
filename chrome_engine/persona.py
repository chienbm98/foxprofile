"""A profile's persistent device identity for the Chrome engine.

fingerprint-chromium derives most of the device from one 32-bit seed (GPU,
canvas/audio noise, fonts, client rects); the persona adds what the seed does
not choose: OS, OS version, browser brand, CPU cores, timezone and language.
It is generated once and stored in the profile directory, so a profile shows
the same device on every launch, like Camoufox's fingerprint.json.
"""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from random import Random
from typing import Any

PERSONA_FILE = "chrome_persona.json"
PLATFORMS = ("windows", "macos", "linux")
BRANDS = ("Chrome", "Edge")
SEED_MAX = 2**31 - 1

# Values Chrome reports in navigator.userAgentData platformVersion, weighted
# roughly by usage. Windows: 10.0.0 = Windows 10, 15.0.0 = 11 23H2, 19.0.0 = 11 24H2.
_PLATFORM_VERSIONS: dict[str, list[tuple[str, float]]] = {
    "windows": [("10.0.0", 0.35), ("15.0.0", 0.25), ("19.0.0", 0.40)],
    "macos": [("14.7.6", 0.25), ("15.6.1", 0.45), ("26.0.1", 0.30)],
    "linux": [("6.8.0", 0.5), ("6.11.0", 0.3), ("6.14.0", 0.2)],
}
_CORES: dict[str, list[tuple[int, float]]] = {
    "windows": [(4, 0.15), (8, 0.35), (12, 0.20), (16, 0.25), (20, 0.05)],
    "macos": [(8, 0.45), (10, 0.25), (12, 0.20), (14, 0.10)],
    "linux": [(4, 0.20), (8, 0.35), (12, 0.20), (16, 0.25)],
}

# What a Mac reports as its screen, in CSS pixels, and the height of the menu bar
# that macOS takes off the work area (availTop). Every Apple laptop and Apple
# display is Retina (devicePixelRatio 2); notched MacBooks have the taller bar.
# (width, height, menu bar, weight)
_MAC_DISPLAYS: list[tuple[tuple[int, int, int], float]] = [
    ((1440, 900, 25), 0.25),  # MacBook Air 13" (M1) default
    ((1470, 956, 37), 0.20),  # MacBook Air 13"/15" default
    ((1512, 982, 37), 0.25),  # MacBook Pro 14" default
    ((1728, 1117, 37), 0.20),  # MacBook Pro 16" default
    ((1680, 1050, 25), 0.05),  # older 15" / scaled external
    ((1920, 1080, 25), 0.05),  # 4K external set to "looks like 1080p"
]
MAC_SCALE = 2
# Work-area insets (CSS pixels) of a Windows desktop at 100%: the 40px taskbar.
WINDOWS_TASKBAR = 40

_LOCALE = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")

# How well a persona OS can be presented on a host OS. fingerprint-chromium
# spoofs navigator, client hints and the WebGL vendor/renderer everywhere, but
# fonts come from the host. A Linux persona keeps the host's real WebGL renderer:
# Direct3D 11 on Windows, the Apple GPU (e.g. "ANGLE Metal Renderer: Apple M1 Pro")
# on macOS. macOS overlay scrollbars are 0px wide, which a Windows persona cannot
# have. Measured with 148.0.7778.215 on Windows 11 and macOS 15 (Apple Silicon).
OK, WARN, UNSUPPORTED = "ok", "warn", "unsupported"
_COMPATIBILITY: dict[tuple[str, str], tuple[str, str]] = {
    ("windows", "macos"): (WARN, "the host's Windows fonts are visible to font probes"),
    ("windows", "linux"): (UNSUPPORTED, "WebGL still reports a Direct3D 11 renderer"),
    ("linux", "windows"): (WARN, "the host's Linux fonts are visible; install Windows fonts"),
    ("linux", "macos"): (WARN, "the host's Linux fonts are visible to font probes"),
    ("macos", "windows"): (
        WARN,
        "the host's macOS fonts are visible to font probes and overlay scrollbars are 0px wide",
    ),
    ("macos", "linux"): (UNSUPPORTED, "WebGL still reports the host's Apple GPU renderer"),
}


class PersonaError(ValueError):
    pass


@dataclass(frozen=True)
class Display:
    """A screen in CSS pixels. `top_inset` is the menu bar (macOS); `scale` the pixel ratio."""

    width: int
    height: int
    top_inset: int = 0
    scale: float = 1

    @property
    def scale_arg(self) -> str:
        return str(int(self.scale)) if float(self.scale).is_integer() else str(self.scale)


def mac_display(seed: int) -> Display:
    """The Mac screen a seed picks. Stable: the same seed always gives the same one."""
    sizes = [d for d, _ in _MAC_DISPLAYS]
    weights = [wt for _, wt in _MAC_DISPLAYS]
    w, h, bar = Random(f"{seed}:display").choices(sizes, weights=weights, k=1)[0]
    return Display(w, h, bar, MAC_SCALE)


@dataclass(frozen=True)
class Persona:
    seed: int
    platform: str
    platform_version: str
    brand: str = "Chrome"
    hardware_concurrency: int = 8
    # None: follow the proxy's exit IP (or the host when there is no proxy).
    timezone: str | None = None
    locale: str | None = None
    # Screen the persona presents in CSS pixels, the height macOS takes for its
    # menu bar, and the pixel ratio. None: macOS personas derive them from the
    # seed (see display), so profiles saved before these fields existed get the
    # same values a new profile with that seed would; other OSes keep the engine's
    # default screen.
    screen_width: int | None = None
    screen_height: int | None = None
    screen_top_inset: int | None = None
    device_scale_factor: float | None = None

    def __post_init__(self) -> None:
        validate(self)

    def with_geo(self, timezone: str | None, locale: str | None) -> Persona:
        """Fill in timezone / locale only where the persona leaves them open."""
        return replace(self, timezone=self.timezone or timezone, locale=self.locale or locale)

    @property
    def display(self) -> Display | None:
        """The screen this persona presents, or None to use the engine's default."""
        if self.screen_width and self.screen_height:
            return Display(
                self.screen_width,
                self.screen_height,
                self.screen_top_inset or 0,
                self.device_scale_factor or (MAC_SCALE if self.platform == "macos" else 1),
            )
        if self.platform == "macos":
            return mac_display(self.seed)
        return None

    def to_args(self) -> list[str]:
        """fingerprint-chromium switches for this persona."""
        args = [
            f"--fingerprint={self.seed}",
            f"--fingerprint-platform={self.platform}",
            f"--fingerprint-platform-version={self.platform_version}",
            f"--fingerprint-brand={self.brand}",
            f"--fingerprint-hardware-concurrency={self.hardware_concurrency}",
        ]
        if self.timezone:
            args.append(f"--timezone={self.timezone}")
        if self.locale:
            args.append(f"--lang={self.locale}")
            args.append(f"--accept-lang={accept_languages(self.locale)}")
        return args

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Persona:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


def validate(p: Persona) -> None:
    if not isinstance(p.seed, int) or not 1 <= p.seed <= SEED_MAX:
        raise PersonaError(f"seed must be an integer in 1..{SEED_MAX}")
    if p.platform not in PLATFORMS:
        raise PersonaError(f"platform must be one of {', '.join(PLATFORMS)}")
    if not _VERSION.match(p.platform_version or ""):
        raise PersonaError("platform_version must look like 15.0.0")
    if p.brand not in BRANDS:
        raise PersonaError(f"brand must be one of {', '.join(BRANDS)}")
    if p.brand == "Edge" and p.platform == "linux":
        raise PersonaError("Edge personas are Windows or macOS only")
    if not isinstance(p.hardware_concurrency, int) or not 1 <= p.hardware_concurrency <= 64:
        raise PersonaError("hardware_concurrency must be 1..64")
    if p.timezone is not None:
        _check_timezone(p.timezone)
    if p.locale is not None and not _LOCALE.match(p.locale):
        raise PersonaError("locale must look like en-US or vi-VN")
    for name in ("screen_width", "screen_height"):
        value = getattr(p, name)
        if value is not None and (not isinstance(value, int) or not 320 <= value <= 8192):
            raise PersonaError(f"{name} must be an integer in 320..8192")
    if (p.screen_width is None) != (p.screen_height is None):
        raise PersonaError("screen_width and screen_height go together")
    if p.screen_top_inset is not None and (
        not isinstance(p.screen_top_inset, int)
        or not 0 <= p.screen_top_inset < (p.screen_height or 0) // 2
    ):
        raise PersonaError("screen_top_inset must be a small non-negative integer")
    if p.device_scale_factor is not None and not (
        isinstance(p.device_scale_factor, (int, float)) and 1 <= p.device_scale_factor <= 4
    ):
        raise PersonaError("device_scale_factor must be 1..4")


def _check_timezone(name: str) -> None:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise PersonaError(f"Unknown timezone {name!r}") from e


def accept_languages(locale: str) -> str:
    """The language list a browser set to `locale` typically sends: vi-VN,vi,en-US,en."""
    langs = [locale]
    base = locale.split("-")[0]
    if base != locale:
        langs.append(base)
    if base != "en":
        langs += ["en-US", "en"]
    return ",".join(langs)


def _pick(rng: Random, weighted: list[tuple[Any, float]]) -> Any:
    values, weights = zip(*weighted, strict=True)
    return rng.choices(values, weights=weights, k=1)[0]


def generate(
    platform: str,
    seed: int | None = None,
    brand: str = "Chrome",
    timezone: str | None = None,
    locale: str | None = None,
) -> Persona:
    """A new persona. The same seed and platform always give the same persona."""
    if platform not in PLATFORMS:
        raise PersonaError(f"platform must be one of {', '.join(PLATFORMS)}")
    seed = seed if seed is not None else 1 + secrets.randbelow(SEED_MAX)
    rng = Random(f"{seed}:{platform}")
    persona = Persona(
        seed=seed,
        platform=platform,
        platform_version=_pick(rng, _PLATFORM_VERSIONS[platform]),
        brand=brand,
        hardware_concurrency=_pick(rng, _CORES[platform]),
        timezone=timezone,
        locale=locale,
    )
    if platform == "macos":
        d = mac_display(seed)
        persona = replace(
            persona,
            screen_width=d.width,
            screen_height=d.height,
            screen_top_inset=d.top_inset,
            device_scale_factor=d.scale,
        )
    return persona


def persona_path(profile_dir: str | Path) -> Path:
    return Path(profile_dir) / PERSONA_FILE


def load(profile_dir: str | Path) -> Persona | None:
    try:
        return Persona.from_json(json.loads(persona_path(profile_dir).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def save(profile_dir: str | Path, persona: Persona) -> None:
    path = persona_path(profile_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(persona.to_json(), indent=2), encoding="utf-8")
    tmp.replace(path)


def load_or_create(profile_dir: str | Path, platform: str, **overrides: Any) -> Persona:
    """The profile's saved persona, generated on first use or when the OS changes.

    `overrides` (timezone, locale, brand, ...) are applied to the saved persona
    without regenerating it, so pinning a timezone keeps the same device. None
    leaves a field as saved; "" clears it (timezone / locale follow the IP again).
    """
    persona = load(profile_dir)
    if persona is None or persona.platform != platform:
        persona = generate(platform)
    overrides = {k: (v or None) for k, v in overrides.items() if v is not None}
    if overrides:
        persona = replace(persona, **overrides)
    save(profile_dir, persona)
    return persona


def compatibility(host: str, platform: str) -> tuple[str, str]:
    """(OK | WARN | UNSUPPORTED, reason) for presenting `platform` on a `host` OS."""
    if host == platform:
        return OK, ""
    return _COMPATIBILITY.get((host, platform), (WARN, "untested combination"))
