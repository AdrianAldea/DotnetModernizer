"""Retrieval over migration notes and over lessons learned in earlier runs.

BM25 suits this corpus: queries are full of exact API names. Phase 4 may add vectors behind `search`.
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Note:
    source: str
    text: str


def _tokens(text: str) -> list[str]:
    split = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)  # SqlConnection also matches "connection"
    return re.findall(r"[a-z0-9]{2,}", f"{text} {split}".lower())


class KnowledgeBase:
    def __init__(self, notes_dir: Path, lessons_file: Path) -> None:
        self._lessons_file = lessons_file
        self._documents: dict[Note, Counter[str]] = {}  # word counts per note, so a search does not split them again
        for path in sorted(notes_dir.glob("*.md")):
            self._add(Note(path.stem, path.read_text("utf-8")))
        if lessons_file.exists():
            for line in lessons_file.read_text("utf-8").splitlines():
                lesson = json.loads(line)
                self._add(Note(f"lesson:{lesson['unit']}", lesson["text"]))

    def _add(self, note: Note) -> None:
        self._documents[note] = Counter(_tokens(note.text))

    def search(self, query: str, limit: int = 3) -> list[Note]:
        if not self._documents:
            return []
        notes, documents = list(self._documents), list(self._documents.values())
        sizes = [document.total() for document in documents]
        average = sum(sizes) / len(sizes)
        scores = [0.0] * len(documents)
        for term in set(_tokens(query)):
            containing = sum(term in document for document in documents)
            weight = math.log(1 + (len(documents) - containing + 0.5) / (containing + 0.5))
            for index, document in enumerate(documents):
                frequency = document[term]
                length = 0.25 + 0.75 * sizes[index] / average
                scores[index] += weight * frequency * 2.5 / (frequency + 1.5 * length)
        ranked = sorted(range(len(documents)), key=lambda index: scores[index], reverse=True)
        return [notes[index] for index in ranked[:limit] if scores[index] > 0]

    def remember(self, unit: str, text: str) -> None:
        """Store a lesson. Callers do this only after the fix it describes was verified."""
        note = Note(f"lesson:{unit}", text)
        if note in self._documents:
            return
        self._add(note)
        self._lessons_file.parent.mkdir(parents=True, exist_ok=True)
        with self._lessons_file.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"unit": unit, "text": text}) + "\n")
