"""A private copy of the solution. The user's own folder is only read."""

import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..project import decode

SKIPPED_FOLDERS = {"bin", "obj", ".git", ".vs", ".idea", "node_modules", "TestResults", ".modernizer"}
SOURCE_SUFFIXES = {".cs", ".cshtml", ".razor"}


def _is_package_folder(path: Path) -> bool:
    """packages.config unpacks everything next to the solution. PackageReference no longer needs that."""
    return path.name == "packages" and path.is_dir() and any(path.glob("*/*.nupkg"))


@dataclass(frozen=True)
class _Format:
    """How a file was stored, so that an edit does not rewrite its line endings or encoding."""

    encoding: str
    newline: str


def _format(data: bytes) -> _Format:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif data.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    else:
        try:
            data.decode("utf-8")
            encoding = "utf-8"
        except UnicodeDecodeError:
            encoding = "cp1252"
    return _Format(encoding, "\r\n" if b"\r\n" in data else "\n")


class Workspace:
    """`source` holds the original copy. `materialize` writes a second copy with changed files."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.source = folder / "source"

    @classmethod
    def create(cls, project: Path, folder: Path) -> "Workspace":
        def skip(directory: str, names: list[str]) -> set[str]:
            base = Path(directory)
            return {
                name
                for name in names
                if name in SKIPPED_FOLDERS or (base / name).is_symlink() or _is_package_folder(base / name)
            }

        shutil.copytree(project, folder / "source", ignore=skip)
        return cls(folder)

    def paths(self) -> list[str]:
        files = (path for path in self.source.rglob("*") if path.is_file())
        return sorted(path.relative_to(self.source).as_posix() for path in files)

    def read(self, path: str) -> str:
        """Return the original text with \\n line endings."""
        return decode((self.source / path).read_bytes()).replace("\r\n", "\n")

    def materialize(self, target: Path, changed: dict[str, str | None]) -> Path:
        """Write the whole solution with `changed` files replaced. None deletes a file.

        `target` must not exist yet.
        """
        shutil.copytree(self.source, target)
        solution_newline = "\r\n" if any(b"\r\n" in path.read_bytes() for path in target.rglob("*.sln*")) else "\n"
        for name, text in changed.items():
            path = target / name
            if text is None:
                path.unlink()
                continue
            stored = _format(path.read_bytes()) if path.exists() else _Format("utf-8", solution_newline)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.replace("\n", stored.newline).encode(stored.encoding))
        return target

    def patch(self, changed: dict[str, str | None]) -> str:
        """A patch that `git apply` accepts in the user's own folder."""
        # Git makes its objects read-only, and Windows does not delete such files. So the folder stays if it must.
        with tempfile.TemporaryDirectory(dir=self.folder, ignore_cleanup_errors=True) as folder:
            return self._patch(changed, Path(folder))

    def _patch(self, changed: dict[str, str | None], folder: Path) -> str:
        repository = folder / "patch"
        shutil.copytree(self.source, repository)
        git = ["git", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "-c", "user.name=modernizer"]
        git += ["-c", "user.email=modernizer@localhost", "-c", "commit.gpgsign=false", "-C", str(repository)]

        def run(*arguments: str) -> bytes:
            return subprocess.run([*git, *arguments], check=True, capture_output=True).stdout

        run("init", "--quiet")
        run("add", "--all", "--force")
        run("commit", "--quiet", "--allow-empty", "--message", "original")
        after = self.materialize(folder / "patched", changed)
        for name, text in changed.items():
            if text is None:
                (repository / name).unlink()
                continue
            (repository / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(after / name, repository / name)
        run("add", "--all", "--force")
        return run("diff", "--cached", "--binary").decode("utf-8", errors="surrogateescape")


class Snapshot:
    """The solution as it looks with some changed files, without writing them to disk. None is a deleted file."""

    def __init__(self, workspace: Workspace, changed: dict[str, str | None] | None = None) -> None:
        self.workspace = workspace
        self.changed = changed or {}
        self.paths = {path for path in {*workspace.paths(), *self.changed} if self.changed.get(path, "") is not None}

    def read(self, path: str) -> str:
        return self.changed[path] if path in self.changed else self.workspace.read(path)

    def texts(self, is_wanted: Callable[[str], bool]) -> dict[str, str]:
        return {path: self.read(path) for path in sorted(self.paths) if is_wanted(path)}
