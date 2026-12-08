"""Pure SQL security validator for the read-only SQL Workbench (API.md Wave 6 pin 4b).

Uses DuckDB's own statement parser (`extract_statements`) plus a comment- and literal-aware
SQL tokenizer so multi-statement batches, DDL/DML/session commands, external file/HTTP
scanners, system/secret functions, and replacement scans are rejected before execution.

No FastAPI imports: raises `SqlGuardError` with a contract error code (`sql_forbidden` or
`sql_syntax_error`) and optional 1-based `line` / `column`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import duckdb

SqlGuardCode = Literal["sql_forbidden", "sql_syntax_error"]

# Unconditionally forbidden function/extension identifiers anywhere outside string literals.
ALWAYS_FORBIDDEN_IDENTIFIERS: frozenset[str] = frozenset(
    {
        "copy_database",
        "delta_scan",
        "duckdb_databases",
        "duckdb_extensions",
        "duckdb_logs",
        "duckdb_secrets",
        "duckdb_settings",
        "duckdb_temporary_files",
        "http_get",
        "http_post",
        "httpfs",
        "iceberg_scan",
        "mysql_scan",
        "parquet_file_metadata",
        "parquet_metadata",
        "parquet_scan",
        "parquet_schema",
        "postgres_attach",
        "postgres_scan",
        "pragma_database_list",
        "pragma_storage_info",
        "pragma_version",
        "read_blob",
        "read_csv",
        "read_csv_auto",
        "read_json",
        "read_json_auto",
        "read_json_objects",
        "read_ndjson",
        "read_ndjson_auto",
        "read_ndjson_objects",
        "read_parquet",
        "read_text",
        "read_xlsx",
        "sniff_csv",
        "sqlite_attach",
        "sqlite_scan",
        "which_secret",
    }
)

# Forbidden only when invoked as a function `name(...)` so benign column names (e.g. `query`) pass.
FORBIDDEN_CALL_FUNCTIONS: frozenset[str] = frozenset(
    {
        "current_setting",
        "getenv",
        "glob",
        "query",
        "query_table",
    }
)

FORBIDDEN_FUNCTIONS: frozenset[str] = ALWAYS_FORBIDDEN_IDENTIFIERS | FORBIDDEN_CALL_FUNCTIONS
ALLOWED_PRAGMAS: frozenset[str] = frozenset({"table_info"})
ALLOWED_SELECT_LEADERS: frozenset[str] = frozenset({"select", "with", "describe", "desc", "show"})
_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")

_CLAUSE_ENDS_FROM: frozenset[str] = frozenset(
    {
        "where",
        "group",
        "having",
        "order",
        "limit",
        "offset",
        "union",
        "intersect",
        "except",
        "qualify",
        "window",
        "fetch",
        "for",
        "values",
        "select",
    }
)

_LINE_RE = re.compile(r"LINE\s+(\d+)\s*:", re.IGNORECASE)
_DOLLAR_TAG_RE = re.compile(r"\$[A-Za-z_0-9]*\$")


@dataclass(frozen=True)
class SqlToken:
    kind: Literal["word", "string", "quoted_ident", "symbol"]
    value: str
    start: int
    end: int


class SqlGuardError(ValueError):
    """Raised when a user-submitted SQL query violates the read-only workbench policy."""

    def __init__(
        self,
        code: SqlGuardCode,
        message: str,
        *,
        line: int | None = None,
        column: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code: SqlGuardCode = code
        self.message = message
        self.line = line
        self.column = column


def tokenize_sql(sql: str) -> list[SqlToken]:
    """Tokenize SQL, stripping `--` and nested `/* ... */` comments while keeping literals."""
    tokens: list[SqlToken] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace():
            i += 1
            continue
        # Line comment: -- ... \n
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            nl = sql.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue
        # Nested block comment: /* ... */
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            depth = 1
            i += 2
            while i < n and depth > 0:
                if sql[i : i + 2] == "/*":
                    depth += 1
                    i += 2
                elif sql[i : i + 2] == "*/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            continue
        # Single-quoted string literal (handles '' escapes)
        if ch == "'":
            start = i
            i += 1
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            tokens.append(SqlToken("string", sql[start:i], start, i))
            continue
        # DuckDB dollar-quoted string literal: $tag$...$tag$
        if ch == "$":
            m = _DOLLAR_TAG_RE.match(sql, i)
            if m:
                tag = m.group(0)
                start = i
                end_pos = sql.find(tag, m.end())
                i = n if end_pos == -1 else end_pos + len(tag)
                tokens.append(SqlToken("string", sql[start:i], start, i))
                continue
        # Double-quoted identifier (handles "" escapes)
        if ch == '"':
            start = i
            i += 1
            buf: list[str] = []
            while i < n:
                if sql[i] == '"':
                    if i + 1 < n and sql[i + 1] == '"':
                        buf.append('"')
                        i += 2
                        continue
                    i += 1
                    break
                buf.append(sql[i])
                i += 1
            tokens.append(SqlToken("quoted_ident", "".join(buf), start, i))
            continue
        # Unquoted identifier / keyword
        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (sql[i].isalnum() or sql[i] in ("_", "$")):
                i += 1
            tokens.append(SqlToken("word", sql[start:i], start, i))
            continue
        # Single-character punctuation / operator symbol
        tokens.append(SqlToken("symbol", ch, i, i + 1))
        i += 1
    return tokens


def _parse_error_position(err_text: str) -> tuple[int | None, int | None]:
    """Extract 1-based (line, column) from a DuckDB parser error when present."""
    match = _LINE_RE.search(err_text)
    if not match:
        return None, None
    line = int(match.group(1))
    col: int | None = None
    lines = err_text.splitlines()
    for idx, text in enumerate(lines):
        m = _LINE_RE.search(text)
        if m and idx + 1 < len(lines):
            caret_line = lines[idx + 1]
            caret_pos = caret_line.find("^")
            if caret_pos >= 0:
                # Subtract the "LINE <n>: " prefix width so column is 1-based within the SQL line.
                prefix_end = m.end()
                if prefix_end < len(text) and text[prefix_end] == " ":
                    prefix_end += 1
                col = max(1, caret_pos - prefix_end + 1)
            break
    return line, col


def _validate_pragma_tokens(tokens: list[SqlToken]) -> None:
    """Allow strictly `PRAGMA table_info(<single table/view identifier or literal>)`."""
    trimmed = [t for t in tokens if not (t.kind == "symbol" and t.value == ";")]
    if (
        len(trimmed) < 5
        or trimmed[0].kind != "word"
        or trimmed[0].value.lower() != "pragma"
        or trimmed[1].kind not in ("word", "quoted_ident")
        or trimmed[1].value.lower() not in ALLOWED_PRAGMAS
        or trimmed[2] != SqlToken("symbol", "(", trimmed[2].start, trimmed[2].end)
        or trimmed[-1] != SqlToken("symbol", ")", trimmed[-1].start, trimmed[-1].end)
    ):
        raise SqlGuardError(
            "sql_forbidden",
            "Only PRAGMA table_info(<table>) is allowed; all other PRAGMA commands are rejected.",
        )
    inner = trimmed[3:-1]
    # Allow single safe table/view identifier, schema.table, or string literal naming one.
    if len(inner) == 1 and inner[0].kind in ("word", "quoted_ident"):
        if not _SAFE_IDENT_RE.fullmatch(inner[0].value):
            raise SqlGuardError(
                "sql_forbidden",
                "PRAGMA table_info accepts only a plain table or view identifier.",
            )
    elif len(inner) == 1 and inner[0].kind == "string":
        unquoted = inner[0].value[1:-1] if inner[0].value.startswith("'") else ""
        if not _SAFE_IDENT_RE.fullmatch(unquoted):
            raise SqlGuardError(
                "sql_forbidden",
                "PRAGMA table_info accepts only a plain table or view identifier.",
            )
    elif (
        len(inner) == 3
        and inner[0].kind in ("word", "quoted_ident")
        and inner[1].kind == "symbol"
        and inner[1].value == "."
        and inner[2].kind in ("word", "quoted_ident")
        and _SAFE_IDENT_RE.fullmatch(inner[0].value)
        and _SAFE_IDENT_RE.fullmatch(inner[2].value)
    ):
        pass
    else:
        raise SqlGuardError(
            "sql_forbidden",
            "PRAGMA table_info accepts only a single table or view name.",
        )


def _strip_explain_prefix(sql: str, tokens: list[SqlToken]) -> str:
    """Return the SQL substring following `EXPLAIN [ANALYZE] [(options...)]`."""
    idx = 0
    if idx < len(tokens) and tokens[idx].kind == "word" and tokens[idx].value.lower() == "explain":
        idx += 1
    if idx < len(tokens) and tokens[idx].kind == "symbol" and tokens[idx].value == "(":
        depth = 1
        idx += 1
        while idx < len(tokens) and depth > 0:
            if tokens[idx].kind == "symbol" and tokens[idx].value == "(":
                depth += 1
            elif tokens[idx].kind == "symbol" and tokens[idx].value == ")":
                depth -= 1
            idx += 1
    if idx < len(tokens) and tokens[idx].kind == "word" and tokens[idx].value.lower() == "analyze":
        idx += 1
    if idx >= len(tokens):
        raise SqlGuardError("sql_syntax_error", "EXPLAIN requires a SELECT statement.")
    return sql[tokens[idx].start :]


def _check_forbidden_constructs(tokens: list[SqlToken]) -> None:
    """Reject forbidden functions/extensions and DuckDB file/HTTP replacement scans."""
    in_from_clause = False
    paren_depth = 0
    from_depth: int | None = None

    for i, tok in enumerate(tokens):
        next_tok = tokens[i + 1] if i + 1 < len(tokens) else None
        is_call = next_tok is not None and next_tok.kind == "symbol" and next_tok.value == "("

        if tok.kind in ("word", "quoted_ident"):
            low = tok.value.lower()
            if low in ALWAYS_FORBIDDEN_IDENTIFIERS:
                raise SqlGuardError(
                    "sql_forbidden",
                    f"External or system function '{tok.value}' is not permitted.",
                )
            if low in FORBIDDEN_CALL_FUNCTIONS and is_call:
                raise SqlGuardError(
                    "sql_forbidden",
                    f"Function '{tok.value}()' is not permitted in the read-only SQL Workbench.",
                )

            if tok.kind == "word":
                if low in ("from", "join", "describe", "desc", "show"):
                    if next_tok is not None and next_tok.kind == "string":
                        raise SqlGuardError(
                            "sql_forbidden",
                            "Direct file or URL scans in FROM/JOIN/DESCRIBE/SHOW are forbidden.",
                        )
                    if low == "from":
                        in_from_clause = True
                        from_depth = paren_depth
                elif in_from_clause and paren_depth == from_depth and low in _CLAUSE_ENDS_FROM:
                    in_from_clause = False
                    from_depth = None
        elif tok.kind == "symbol":
            if tok.value == "(":
                paren_depth += 1
            elif tok.value == ")":
                if in_from_clause and from_depth is not None and paren_depth == from_depth:
                    in_from_clause = False
                    from_depth = None
                paren_depth = max(0, paren_depth - 1)
            elif (
                tok.value == ","
                and in_from_clause
                and paren_depth == from_depth
                and next_tok is not None
                and next_tok.kind == "string"
            ):
                raise SqlGuardError(
                    "sql_forbidden",
                    "Direct file or URL scans in FROM clauses are not permitted.",
                )


def _extract_statements(sql: str) -> list[duckdb.Statement]:
    con = duckdb.connect(
        ":memory:",
        config={"enable_external_access": False, "allow_unsigned_extensions": False},
    )
    try:
        return list(con.extract_statements(sql))
    except duckdb.Error as exc:
        err_text = str(exc)
        line, column = _parse_error_position(err_text)
        first_line = err_text.splitlines()[0] if err_text else "Invalid SQL syntax."
        raise SqlGuardError("sql_syntax_error", first_line, line=line, column=column) from exc
    finally:
        con.close()


def validate_sql(sql: str, *, _allow_explain: bool = True) -> str:
    """Validate a read-only SQL Workbench query and return the stripped SQL string.

    Enforces API.md Wave 6 pin 4b:
    - Non-empty, single statement (via DuckDB's `extract_statements`).
    - Statement allow-list: SELECT, WITH ... SELECT, DESCRIBE, SHOW, EXPLAIN <allowed SELECT>,
      and PRAGMA table_info(<table>) only.
    - Rejects all DDL/DML/session/extension statements, forbidden file/HTTP/system functions,
      and string-literal replacement scans in FROM/JOIN clauses.
    """
    stripped = sql.strip()
    if not stripped:
        raise SqlGuardError("sql_syntax_error", "SQL query cannot be empty.")

    tokens = tokenize_sql(stripped)
    if not tokens:
        raise SqlGuardError("sql_syntax_error", "SQL query contains no executable statement.")

    statements = _extract_statements(stripped)
    if len(statements) == 0:
        raise SqlGuardError("sql_syntax_error", "SQL query contains no executable statement.")
    if len(statements) > 1:
        raise SqlGuardError(
            "sql_forbidden",
            "Only a single SQL statement is permitted per request.",
        )

    stmt_type = statements[0].type
    if stmt_type == duckdb.StatementType.SELECT:
        if tokens[0].kind != "word" or tokens[0].value.lower() not in ALLOWED_SELECT_LEADERS:
            raise SqlGuardError(
                "sql_forbidden",
                "Only SELECT, WITH, DESCRIBE, SHOW, EXPLAIN, and PRAGMA table_info statements "
                "are permitted.",
            )
    elif stmt_type == duckdb.StatementType.EXPLAIN:
        if not _allow_explain:
            raise SqlGuardError("sql_forbidden", "Nested EXPLAIN statements are not permitted.")
        inner_sql = _strip_explain_prefix(stripped, tokens)
        # Inner statement must itself be an allowed read-only SELECT (never EXPLAIN COPY/INSERT).
        inner_stmts = _extract_statements(inner_sql)
        if len(inner_stmts) != 1 or inner_stmts[0].type != duckdb.StatementType.SELECT:
            raise SqlGuardError(
                "sql_forbidden",
                "EXPLAIN is only permitted on read-only SELECT, WITH, DESCRIBE, or SHOW queries.",
            )
        validate_sql(inner_sql, _allow_explain=False)
    elif stmt_type == duckdb.StatementType.PRAGMA:
        _validate_pragma_tokens(tokens)
    else:
        raise SqlGuardError(
            "sql_forbidden",
            f"Statement type {stmt_type.name} is not permitted in the read-only SQL Workbench.",
        )

    _check_forbidden_constructs(tokens)
    return stripped
