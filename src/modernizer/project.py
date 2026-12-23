"""Loads the project to migrate, as described by its modernizer.json."""

import json
from pathlib import Path

from pydantic import BaseModel


class BehaviorCheck(BaseModel):
    harness: str
    cases: str
    legacy_files: list[str]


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
        return cls(root=root, **json.loads((root / "modernizer.json").read_text("utf-8")))

    def read(self, relative: str) -> str:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"{relative} is outside the project")
        return path.read_text("utf-8-sig")

    def sources(self) -> list[dict]:
        found = []
        for kind, directory, pattern in (("csharp", self.csharp_dir, "*.cs"), ("sql", self.sql_dir, "*.sql")):
            for path in sorted((self.root / directory).glob(pattern)):
                found.append({"id": path.name, "kind": kind, "path": f"{directory}/{path.name}"})
        return found

    def target(self, unit_id: str) -> str:
        return self.sql_targets.get(unit_id, unit_id)
