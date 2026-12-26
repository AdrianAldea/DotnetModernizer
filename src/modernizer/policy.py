"""Deterministic guardrails: what may leave for a model, and what may come back."""

import re

_SQL_STRING = "Builds SQL from strings instead of parameters"
_STATEMENT = r'(select\b[^;"]*\bfrom|insert\s+into|update\b[^;"]*\bset|delete\s+from)\b'
_CSHARP = {
    r"\bSystem\.Data\.SqlClient\b|\bSqlConnection\b": "Still uses SqlClient",
    r"\bConfigurationManager\b": "Still uses ConfigurationManager",
    r"\bHttpContext\.Current\b|\bSystem\.Web\b": "Still uses System.Web",
    r"\b(ArrayList|Hashtable|DataSet)\b": "Still uses a legacy collection or DataSet",
    r'"\s*(SELECT|INSERT|UPDATE|DELETE)\b[^;"]*"\s*\+|(\$@?|@\$)"+\s*(SELECT|INSERT|UPDATE|DELETE)\b': _SQL_STRING,
    # Lowercase SQL needs a second keyword, so that a message such as "Delete " + name is allowed.
    rf'(?i:"\s*{_STATEMENT}[^;"]*"\s*\+|(\$@?|@\$)"+\s*{_STATEMENT})': _SQL_STRING,
    r"\b(Process\.Start|DllImport|LibraryImport|HttpClient|Socket)\b|\bunsafe\b": (
        "Uses a process, network or native API that needs human review"
    ),
}
# The end of a text, a plus and the start of the next one. A long statement is often split like this, which is safe.
_BETWEEN_TEXTS = re.compile(r'"\s*\+\s*@?"')
_SQL = {
    r"^\s*GO\s*$": "Contains the GO batch separator",
    r"\b(NVARCHAR|GETDATE|ISNULL|DATEADD)\b": "Contains T-SQL syntax",
    r"^\s*\\|\bCOPY\b|\bSET\s+(SESSION|ROLE)\b|\b(DROP|ALTER)\s+(DATABASE|ROLE)\b|\bCREATE\s+(ROLE|EXTENSION)\b": (
        "Contains a psql, COPY or administrative command"
    ),
}


def violations(kind: str, code: str) -> list[str]:
    if not code.strip():
        return ["The file is empty"]
    if kind == "csharp":
        code = re.sub(r"(?<!:)//[^\n]*|/\*.*?\*/", " ", code, flags=re.DOTALL)
        code = _BETWEEN_TEXTS.sub("", code)
        rules, flags = _CSHARP, re.MULTILINE
    else:
        code = re.sub(r"--[^\n]*|/\*.*?\*/", " ", code, flags=re.DOTALL)
        rules, flags = _SQL, re.MULTILINE | re.IGNORECASE
    found = {}
    for pattern, message in rules.items():
        if match := re.search(pattern, code, flags):
            found.setdefault(message, " ".join(match.group().split())[:60])
    return [f"{message}: {text}" for message, text in found.items()]  # the text shows what to replace


_CREDENTIAL = re.compile(
    r'("[^"\n]*?\b(?:Password|Pwd|AccountKey|SharedAccessKey)[ ]*=)(?![\s\'@{])[^;"\n]+', re.IGNORECASE
)


def redact(source: str) -> str:
    """Hide connection string credentials before source code is sent to a model."""
    return _CREDENTIAL.sub(r"\1<redacted>", source)
