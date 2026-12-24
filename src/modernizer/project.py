"""The project to migrate: its modernizer.json and its source files."""

import json
import re
from fnmatch import fnmatch
from pathlib import Path

from pydantic import BaseModel

from .characterization import Cases, write_harness

CONFIG = "modernizer.json"
_SKIPPED_FOLDERS = {"bin", "obj", "packages", "node_modules", "TestResults"}
_SKIPPED_FILES = ("*.Designer.cs", "*.designer.cs", "*.g.cs", "*.g.i.cs", "AssemblyInfo.cs")


class BehaviorCheck(BaseModel):
    cases: str
    legacy_files: list[str]
    harness: str = ""  # a C# file. Without one, it is generated from `cases`
    legacy_namespaces: list[str] = []  # for the generated harness


class Project(BaseModel):
    """Files are identified by their path below `csharp_dir` or `sql_dir`, such as Services/OrderService.cs."""

    root: Path
    name: str
    root_namespace: str
    csharp_dir: str = "."
    sql_dir: str = "."
    exclude: list[str] = []  # patterns such as "Tests/*"
    sql_targets: dict[str, str] = {}
    contracts: dict[str, str] = {}  # names and signatures the checks rely on; sent to the model
    sql_setup: dict[str, str] = {}  # existing objects that a script needs before it can run
    behavior_checks: dict[str, BehaviorCheck] = {}
    sql_checks: dict[str, str] = {}

    @classmethod
    def load(cls, root: Path) -> "Project":
        root = root.resolve()
        if not (root / CONFIG).exists():
            raise FileNotFoundError(f"{root} has no {CONFIG}. Create one with: modernizer init {root}")
        try:
            project = cls(root=root, **json.loads((root / CONFIG).read_text("utf-8-sig")))
        except ValueError as error:  # invalid JSON or a missing field
            raise ValueError(f"{root / CONFIG} is not valid: {error}") from error
        project._check_names()
        for check in project.behavior_checks.values():
            project.harness(check)  # so that a mistake in a cases file is found before the run starts
        return project

    def _check_names(self) -> None:
        """A misspelled name would silently turn a check off, so it is an error. So is an unusable target."""
        known = {source["id"]: source["kind"] for source in self.sources()}
        named = {*self.sql_targets, *self.contracts, *self.sql_setup, *self.behavior_checks, *self.sql_checks}
        if unknown := named - known.keys():
            raise ValueError(f"{CONFIG} names files that do not exist: {', '.join(sorted(unknown))}")
        owners: dict[str, str] = {}
        for name in sorted(name for name, kind in known.items() if kind == "sql"):
            target = self.target([name])
            if not target or target.startswith("/") or ".." in target.split("/") or "\\" in target or ":" in target:
                raise ValueError(f"The target of {name} must be a path below the output folder: {target!r}")
            if other := owners.get(target.lower()):  # one would overwrite the other
                raise ValueError(f"{other} and {name} have the same target: {target}")
            owners[target.lower()] = name

    def harness(self, check: BehaviorCheck) -> str:
        if check.harness:
            return self.read(check.harness)
        try:
            cases = Cases.model_validate_json(self.read(check.cases))
        except ValueError as error:
            raise ValueError(f"{check.cases} is not valid: {error}") from error
        return write_harness(cases, self.root_namespace, check.legacy_namespaces)

    def read(self, relative: str) -> str:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"{relative} is outside the project")
        return decode(path.read_bytes())

    def sources(self) -> list[dict]:
        found = []
        for kind, folder, pattern in (("csharp", self.csharp_dir, "*.cs"), ("sql", self.sql_dir, "*.sql")):
            base = self.root / folder
            for path in sorted(base.rglob(pattern)):
                name = path.relative_to(base).as_posix()
                if path.is_file() and not self._is_skipped(name):
                    found.append({"id": name, "kind": kind, "path": path.relative_to(self.root).as_posix()})
        return found

    def _is_skipped(self, name: str) -> bool:
        *folders, file = name.split("/")
        return (
            any(folder in _SKIPPED_FOLDERS or folder.startswith(".") for folder in folders)
            or any(fnmatch(file, pattern) for pattern in _SKIPPED_FILES)
            or any(fnmatch(name, pattern) for pattern in self.exclude)
        )

    def target(self, sources: list[str]) -> str:
        """The migrated file for one source file, or for several that depend on each other."""
        first = sources[0]
        if len(sources) == 1:
            return self.sql_targets.get(first, first)
        folder, _, _ = first.rpartition("/")
        stems = [Path(source).stem for source in sources]
        name = "_".join(stems) if len(stems) == 2 else f"{stems[0]}_and_{len(stems) - 1}_more"
        return f"{folder}/{name}{Path(first).suffix}".lstrip("/")

    def source_of(self, unit: dict) -> str:
        if len(unit["paths"]) == 1:
            return self.read(unit["paths"][0])
        comment = "//" if unit["kind"] == "csharp" else "--"
        return "\n\n".join(f"{comment} File: {path}\n{self.read(path)}" for path in unit["paths"])


def decode(data: bytes) -> str:
    """Old Visual Studio and SSMS files are often UTF-16 or Windows-1252."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def initialize(root: Path) -> Project:
    """Write a starter modernizer.json for an existing folder."""
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"{root} is not a folder")
    path = root / CONFIG
    if path.exists():
        raise ValueError(f"{path} already exists")
    words = re.findall(r"[A-Za-z0-9]+", root.name)
    namespace = ".".join(word[0].upper() + word[1:] for word in words if not word[0].isdigit()) or "Migrated"
    config = {
        "name": root.name,
        "root_namespace": namespace,
        "csharp_dir": ".",
        "sql_dir": ".",
        "exclude": ["*Tests/*", "*Migrations/*"],
        "sql_targets": {},
        "contracts": {},
        "behavior_checks": {},
        "sql_checks": {},
    }
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return Project.load(root)
