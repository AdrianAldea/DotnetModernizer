"""Asks NuGet which versions of a package exist. This is the only network call the tool makes itself."""

import asyncio
import json
import re
import urllib.error
import urllib.request

_URL = "https://api.nuget.org/v3-flatcontainer/{id}/index.json"


async def versions(package: str) -> list[str] | None:
    """Return all versions, [] for an unknown package, or None if NuGet cannot be reached."""
    if not re.fullmatch(r"[\w.\-]+", package):
        return []

    def fetch() -> list[str] | None:
        try:
            with urllib.request.urlopen(_URL.format(id=package.lower()), timeout=15) as response:
                return json.load(response)["versions"]
        except urllib.error.HTTPError as error:
            return [] if error.code == 404 else None
        except (OSError, ValueError, KeyError):
            return None

    return await asyncio.to_thread(fetch)
