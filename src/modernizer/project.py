"""Loads the project to migrate, as described by its modernizer.json."""

import codecs
import json
from pathlib import Path

from pydantic import BaseModel


class ProjectError(ValueError):
    """The project or its modernizer.json needs a fix by the user."""


class BehaviorCheck(BaseModel):
    cases: str  # inputs, see characterization.py
    legacy_files: list[str]
    legacy_namespaces: list[str]


class Project(BaseModel):
    root: Path
    name: str
    root_namespace: str
    csharp_dir: str
    sql_dir: str
    sql_targets: dict[str, str] = {}
    behavior_checks: dict[str, BehaviorCheck] = {}
    sql_checks: dict[str, str] = {}

    @classmethod
    def load(cls, root: Path) -> "Project":
        root = root.resolve()
        path = root / "modernizer.json"
        if not path.exists():
            raise ProjectError(f"{path} does not exist")
        try:
            project = cls(root=root, **json.loads(path.read_text("utf-8-sig")))
        except ValueError as error:  # invalid JSON or a missing field
            raise ProjectError(f"{path} is not valid: {error}") from error
        project._check_names()
        return project

    def _check_names(self) -> None:
        """A misspelled name would silently turn a check off, so it is an error. So is an unusable target."""
        known = {source["id"] for source in self.sources()}
        if not known:
            raise ProjectError(f"No .cs files in {self.csharp_dir}/ and no .sql files in {self.sql_dir}/")
        if unknown := {*self.sql_targets, *self.sql_checks, *self.behavior_checks} - known:
            raise ProjectError(f"modernizer.json names files that do not exist: {', '.join(sorted(unknown))}")
        owners: dict[str, str] = {}
        for unit_id in sorted(known):
            target = self.target(unit_id)
            if not target or Path(target).name != target:
                raise ProjectError(f"The target of {unit_id} must be a plain file name: {target!r}")
            if other := owners.get(target.lower()):  # one would overwrite the other
                raise ProjectError(f"{other} and {unit_id} have the same target: {target}")
            owners[target.lower()] = unit_id

    def read(self, relative: str) -> str:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"{relative} is outside the project")
        data = path.read_bytes()
        utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))  # SQL Server Management Studio
        try:
            return data.decode("utf-16" if utf16 else "utf-8-sig").replace("\r\n", "\n")
        except UnicodeDecodeError as error:  # guessing a code page could silently change text
            raise ProjectError(f"{relative} is not UTF-8. Convert it first, then run again.") from error

    def sources(self) -> list[dict]:
        found = []
        for kind, directory, pattern in (("csharp", self.csharp_dir, "*.cs"), ("sql", self.sql_dir, "*.sql")):
            for path in sorted((self.root / directory).glob(pattern)):
                found.append({"id": path.name, "kind": kind, "path": f"{directory}/{path.name}"})
        return found

    def target(self, unit_id: str) -> str:
        return self.sql_targets.get(unit_id, unit_id)
