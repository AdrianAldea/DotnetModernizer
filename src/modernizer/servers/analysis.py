"""MCP server: static analysis of legacy source. Read-only, with no file or network access."""

import re
from typing import Any

import tree_sitter_c_sharp
from mcp.server import MCPServer
from tree_sitter import Language, Node, Parser

server = MCPServer("modernizer-analysis")
_CSHARP = Language(tree_sitter_c_sharp.language())
_TYPE_NODES = {
    "class_declaration",
    "interface_declaration",
    "struct_declaration",
    "enum_declaration",
    "record_declaration",
    "delegate_declaration",
}

CSHARP_RISKS = {
    "sqlclient": (r"\bSql(Connection|Command|DataAdapter)\b", "SqlClient data access"),
    "dataset": (r"\bData(Set|Table|Row)\b", "DataSet or DataTable"),
    "sql-concatenation": (
        r'"\s*(SELECT|INSERT|UPDATE|DELETE)\b[^;]*?"\s*\+',
        "SQL built by concatenation (injection)",
    ),
    "configuration-manager": (r"\bConfigurationManager\b", "ConfigurationManager settings"),
    "httpcontext": (r"\bHttpContext\.Current\b", "HttpContext.Current from System.Web"),
    "non-generic-collection": (r"\b(ArrayList|Hashtable)\b", "Non-generic collection"),
    "implicit-rounding": (r"Math\.Round\([^;]*\)", "Decimal rounding with an implicit midpoint rule"),
}
SQL_RISKS = {
    "identity": (r"\bIDENTITY\s*\(", "IDENTITY column"),
    "tsql-type": (r"\b(NVARCHAR|BIT|DATETIME)\b", "T-SQL data type"),
    "result-set-procedure": (r"\bCREATE\s+(OR\s+ALTER\s+)?PROC(EDURE)?\b", "Stored procedure returning rows"),
    "top": (r"\bSELECT\s+TOP\b", "TOP row limit"),
    "date-functions": (r"\b(GETDATE|DATEADD|DATEDIFF)\b", "T-SQL date function"),
    "null-ordering": (r"\bORDER\s+BY\b", "ORDER BY that may depend on NULL ordering"),
}


def _walk(node: Node):
    stack = [node]  # not recursive: a long string concatenation nests thousands of levels deep
    while stack:
        current = stack.pop()
        yield current
        stack.extend(current.children)


def _risks(source: str, rules: dict[str, tuple[str, str]]) -> list[dict]:
    found = []
    for rule, (pattern, description) in rules.items():
        match = re.search(pattern, source, re.IGNORECASE | re.DOTALL)
        if match:
            line = source.count("\n", 0, match.start()) + 1
            found.append({"id": rule, "description": description, "line": line})
    return found


@server.tool()
def analyze_csharp(source: str) -> dict[str, Any]:
    """List the declared types, referenced identifiers and migration risks of one C# file."""
    root = Parser(_CSHARP).parse(source.encode()).root_node
    declares, references = set(), set()
    for node in _walk(root):
        if node.type in _TYPE_NODES and (name := node.child_by_field_name("name")):
            declares.add(name.text.decode())
        elif node.type == "identifier":
            references.add(node.text.decode())
    return {
        "declares": sorted(declares),
        "references": sorted(references - declares),
        "risks": _risks(source, CSHARP_RISKS),
        "parse_errors": root.has_error,
    }


@server.tool()
def analyze_tsql(source: str) -> dict[str, Any]:
    """List the declared objects, referenced objects and migration risks of one T-SQL script."""
    code = re.sub(r"--[^\n]*|/\*.*?\*/", " ", source, flags=re.DOTALL)
    name = r"((?:\[[^\]]+\]|\w+)(?:\.(?:\[[^\]]+\]|\w+))*)"  # dbo.Orders or [dbo].[Order Details]
    create = r"\bCREATE\s+(?:OR\s+ALTER\s+)?(?:TABLE|VIEW|PROC(?:EDURE)?|FUNCTION)\s+"
    declares = re.findall(create + name, code, re.IGNORECASE)
    references = re.findall(r"\b(?:FROM|JOIN|INTO|UPDATE|REFERENCES|EXEC(?:UTE)?)\s+" + name, code, re.IGNORECASE)

    def bare(names: list[str]) -> set[str]:
        return {re.findall(r"\[[^\]]+\]|\w+", name)[-1].strip("[]") for name in names}

    return {
        "declares": sorted(bare(declares)),
        "references": sorted(bare(references) - bare(declares)),
        "risks": _risks(source, SQL_RISKS),
        "parse_errors": False,
    }


if __name__ == "__main__":
    server.run()
