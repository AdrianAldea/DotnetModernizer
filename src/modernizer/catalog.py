"""The projects that the web app offers: those named on the command line, and those loaded in the page.

The page can only load folders below one root, because the web app has no login. The user's folders are
only read. The list of loaded projects is kept in the folder of the run store, so it survives a restart.
"""

import json
import os
import stat
import threading
from dataclasses import dataclass
from pathlib import Path

from .project import CONFIG, Project
from .upgrade.rules import PROJECT_SUFFIXES
from .upgrade.workspace import SKIPPED_FOLDERS

_SOLUTION_SUFFIXES = {".sln", ".slnx"}
_SEARCH_DEPTH = 4  # levels below the chosen folder in which a project file is looked for


@dataclass(frozen=True)
class Offer:
    """A folder that this server may work on. A modernizer.json marks a file-by-file migration."""

    name: str
    root: Path
    is_loaded: bool = False  # in the page, so it can be removed there

    @property
    def kind(self) -> str:
        return "migration" if (self.root / CONFIG).exists() else "upgrade"


class Catalog:
    def __init__(self, named: list[Path], root: Path, saved: Path) -> None:
        self.root = root.expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError(f"{self.root} is not a folder")
        self.skipped: list[str] = []  # why a project that was loaded earlier is not offered now
        self._saved = saved
        self._lock = threading.Lock()  # the web app calls load and remove from several threads
        self._offers: dict[str, Offer] = {}
        for path in named:
            folder = path.resolve()
            if not folder.is_dir():
                raise ValueError(f"{folder} is not a folder")
            self._add(folder)
        for text in self._read():
            try:
                self._add(self._loadable(text), is_loaded=True)
            except (ValueError, OSError) as error:
                self.skipped.append(str(error))

    @property
    def offers(self) -> list[Offer]:
        return list(self._offers.values())

    def get(self, name: str) -> Offer | None:
        return self._offers.get(name)

    def at(self, folder: Path) -> Offer | None:
        return next((offer for offer in self.offers if offer.root == folder), None)

    def load(self, text: str) -> Offer:
        """Offer the folder that the user chose. Raise ValueError if it cannot be used."""
        folder = self._loadable(text)
        with self._lock:
            if known := self.at(folder):
                return known
            offer = self._add(folder, is_loaded=True)
            self._write([*self._read(), str(folder)])
            return offer

    def remove(self, name: str) -> None:
        """Forget a loaded project. Its folder and its runs stay."""
        with self._lock:
            offer = self._offers.pop(name)
            self._write([text for text in self._read() if text != str(offer.root)])

    def browse(self, text: str = "") -> dict:
        """The folders inside one folder, for the folder picker."""
        folder = self._inside(text) if text else self.root
        try:
            children = [Path(entry.path) for entry in os.scandir(folder) if _is_visible(entry)]
        except OSError as error:
            raise ValueError(f"{folder} cannot be read: {error.strerror}") from error
        children.sort(key=lambda child: child.name.lower())
        return {
            "path": str(folder),
            "parent": None if folder == self.root else str(folder.parent),
            "is_project": _has_project(folder),
            "folders": [
                {"name": child.name, "path": str(child), "is_project": _has_project(child)} for child in children
            ],
        }

    def _add(self, folder: Path, is_loaded: bool = False) -> Offer:
        base = Project.load(folder).name if (folder / CONFIG).exists() else folder.name
        name, number = base, 2
        while name in self._offers and self._offers[name].root != folder:
            name, number = f"{base} ({number})", number + 1
        if name not in self._offers:
            self._offers[name] = Offer(name, folder, is_loaded)
        return self._offers[name]

    def _inside(self, text: str) -> Path:
        path = Path(text.strip().strip('"')).expanduser()  # "Copy as path" in Windows adds quotes
        if not path.is_absolute():
            raise ValueError("Enter the full path of the folder.")
        folder = path.resolve()  # follows links, so a link cannot lead out of the root
        if not folder.is_relative_to(self.root):
            raise ValueError(
                f"{folder} is outside {self.root}. To load it, restart the server with --root and a folder above it."
            )
        if not folder.is_dir():
            raise ValueError(f"{folder} is not a folder")
        return folder

    def _loadable(self, text: str) -> Path:
        folder = self._inside(text)
        if Path.home().resolve().is_relative_to(folder):
            raise ValueError(f"{folder} holds more than one project. Choose the folder of one solution.")
        if not _has_project(folder, _SEARCH_DEPTH):
            raise ValueError(f"{folder} has no solution, project file or {CONFIG}.")
        if (folder / CONFIG).exists():
            Project.load(folder)  # raises if the file is not valid
        return folder

    def _read(self) -> list[str]:
        return json.loads(self._saved.read_text("utf-8")) if self._saved.exists() else []

    def _write(self, folders: list[str]) -> None:
        self._saved.parent.mkdir(parents=True, exist_ok=True)
        unfinished = self._saved.with_suffix(".tmp")
        unfinished.write_text(json.dumps(folders, indent=2), "utf-8")
        unfinished.replace(self._saved)  # a crash while writing must not lose the list


def _is_visible(entry: os.DirEntry) -> bool:
    if entry.name.startswith((".", "$")) or entry.name in SKIPPED_FOLDERS or entry.is_symlink():
        return False
    try:
        attributes = getattr(entry.stat(), "st_file_attributes", 0)  # exists only on Windows
        return entry.is_dir() and not attributes & stat.FILE_ATTRIBUTE_HIDDEN
    except OSError:
        return False


def _has_project(folder: Path, depth: int = 0) -> bool:
    """Whether the folder, or one up to `depth` levels below it, holds something to work on."""
    try:
        entries = list(os.scandir(folder))
    except OSError:  # no permission
        return False
    for entry in entries:
        if entry.name == CONFIG or Path(entry.name).suffix.lower() in PROJECT_SUFFIXES | _SOLUTION_SUFFIXES:
            return True
    return depth > 0 and any(_has_project(Path(entry.path), depth - 1) for entry in entries if _is_visible(entry))
