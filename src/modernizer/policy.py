"""Deterministic guardrails, applied to generated code before anything compiles or runs it."""

import re

_CSHARP = {
    r"\bSystem\.Data\.SqlClient\b|\bSqlConnection\b": "Still uses SqlClient",
    r"\bConfigurationManager\b": "Still uses ConfigurationManager",
    r"\bHttpContext\.Current\b|\bSystem\.Web\b": "Still uses System.Web",
    r"\b(ArrayList|Hashtable|DataSet)\b": "Still uses a legacy collection or DataSet",
    r'"\s*(SELECT|INSERT|UPDATE|DELETE)\b[^;"]*"\s*\+|\$"+\s*(SELECT|INSERT|UPDATE|DELETE)\b': (
        "Builds SQL from strings instead of parameters"
    ),
    r"\b(Process\.Start|DllImport|LibraryImport|HttpClient|Socket)\b|\bunsafe\b": (
        "Uses a process, network or native API that needs human review"
    ),
}
_SQL = {
    r"^\s*GO\s*$": "Contains the GO batch separator",
    r"\b(NVARCHAR|GETDATE|ISNULL|DATEADD)\b": "Contains T-SQL syntax",
    r"^\s*\\|\bCOPY\b|\b(DROP|ALTER)\s+(DATABASE|ROLE)\b|\bCREATE\s+(ROLE|EXTENSION)\b": (
        "Contains a psql command or an administrative statement"
    ),
}


def violations(kind: str, code: str) -> list[str]:
    if not code.strip():
        return ["The file is empty"]
    if kind == "csharp":
        code = re.sub(r"(?<!:)//[^\n]*|/\*.*?\*/", " ", code, flags=re.DOTALL)
        rules, flags = _CSHARP, re.MULTILINE
    else:
        code = re.sub(r"--[^\n]*|/\*.*?\*/", " ", code, flags=re.DOTALL)
        rules, flags = _SQL, re.MULTILINE | re.IGNORECASE
    return [message for pattern, message in rules.items() if re.search(pattern, code, flags)]
