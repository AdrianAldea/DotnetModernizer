"""What the tool knows about .NET versions.

A version is a number that sorts by age: 0 is .NET Framework, 1.0 to 3.1 are the versions of .NET Core,
and 5 and later are whole numbers.
"""

import re
from datetime import date

FRAMEWORK = 0
# From Microsoft's .NET support policy, checked in December 2026.
SUPPORT_ENDS = {
    3.1: date(2022, 12, 13),
    5: date(2022, 5, 10),
    6: date(2024, 11, 12),
    7: date(2024, 5, 14),
    8: date(2026, 11, 10),
    9: date(2026, 11, 10),
    10: date(2028, 11, 14),
    11: date(2028, 11, 14),
}
OLDEST_TARGET = 8
RECOMMENDED = 10
# Images exist only for these old versions. The others run on the next one, which .NET allows on request.
_STAND_INS = {1.0: 2.1, 1.1: 2.1, 2.0: 2.1, 2.2: 3.1, 3.0: 3.1}

# Matches net6.0, net10.0-windows10.0.19041.0 and netcoreapp2.1, but not net48 or netstandard2.0.
MONIKER = re.compile(
    r"(?<![\w.])(?:netcoreapp(?P<core>[1-3]\.\d)|net(?P<net>[5-9]|[1-9]\d)\.0)(?P<platform>-[a-z]+[\d.]*)?(?![\w.])"
)
# net20, net472 and net48, but not net6.0
LEGACY_MONIKER = re.compile(r"(?<![\w.])net[234]\d{1,2}(?![\w.])")


def number(text: str) -> float:
    """2.1 stays 2.1, and 10.0 becomes the whole number 10."""
    value = float(text)
    return int(value) if value >= 5 else value


def version_of(match: re.Match) -> float:
    return number(match["core"] or match["net"])


def sdk_tag(version: float) -> str:
    return f"{version:.1f}"


def moniker(version: float) -> str:
    return f"net{'' if version >= 5 else 'coreapp'}{sdk_tag(version)}"


def label(version: float) -> str:
    if version == FRAMEWORK:
        return ".NET Framework"
    return f".NET {version}" if version >= 5 else f".NET Core {sdk_tag(version)}"


def since(version: float) -> str:
    """How to say when a change came. 1 stands for every difference from .NET Framework."""
    return "in .NET, unlike .NET Framework" if version == 1 else f"since {label(version)}"


def runs_on(version: float) -> float:
    """The version whose image builds and runs the old solution."""
    return _STAND_INS.get(version, version)


def image_of(version: float) -> str:
    """The name under which the sandbox knows the image for a version."""
    return "framework" if version == FRAMEWORK else sdk_tag(runs_on(version))


def is_moniker_of(name: str, version: float) -> bool:
    match = MONIKER.fullmatch(name)
    return version_of(match) == version if match else version == FRAMEWORK and bool(LEGACY_MONIKER.fullmatch(name))


def parse_target(text: str) -> int:
    """Accept 10, 10.0 and net10.0."""
    match = re.fullmatch(r"(?:net)?(\d+)(?:\.0)?", text.strip().lower())
    version = int(match[1]) if match else 0
    if version < OLDEST_TARGET or version not in SUPPORT_ENDS:
        known = ", ".join(str(item) for item in SUPPORT_ENDS if item >= OLDEST_TARGET)
        raise ValueError(f"Unknown target version: {text}. Choose one of: {known}")
    return version


def support_warning(target: int, today: date) -> str:
    end = SUPPORT_ENDS[target]
    if today <= end:
        return ""
    return (
        f"{label(target)} has had no security updates since {end:%d %B %Y}. "
        f"{label(RECOMMENDED)} is the current long-term release, supported until "
        f"{SUPPORT_ENDS[RECOMMENDED]:%B %Y}."
    )
