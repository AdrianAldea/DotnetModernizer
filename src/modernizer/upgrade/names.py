"""Lists of names that are stored as text files next to this module."""

from pathlib import Path


def read_names(file: str) -> list[str]:
    lines = Path(__file__).with_name(file).read_text("utf-8").splitlines()
    return [line for line in lines if line and not line.startswith("#")]
