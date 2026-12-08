"""Pure SQL security validator for the read-only SQL Workbench (API.md Wave 6 pin 4b).

Second defense-in-depth layer (behind the hardened read-only DuckDB connection in
`app.db.database.READ_ONLY_CONFIG`). Uses DuckDB's own statement parser (`extract_statements`)
and AST serializer (`json_serialize_sql`) to enforce:
- Single statement only (multi-statement batches rejected).
- Statement allow-list: `SELECT`, `WITH ... SELECT`, `DESCRIBE` (`DESC`), `SHOW` (`SHOW TABLES`
  or `SHOW <table>`), and `EXPLAIN` / `EXPLAIN ANALYZE` of an allowed read-only query.
  No `PRAGMA` statements are allowed (`DESCRIBE` and `pragma_table_info()` cover metadata).
- Table-function allow-list (`range`, `generate_series`, `unnest`, `pragma_table_info`): every
  other table function (file/HTTP/extension/catalog/system scanners) is rejected by default.
- Base-table validation: rejects string-literal and quoted-identifier replacement scans (and
  enforces membership in `allowed_tables` when the active dataset catalog is supplied).
- Scalar function denylist blocking environment/config/secret/file/HTTP probing.
- Size bounds on scalar functions whose output size an argument sets (`range()` as a list,
  `repeat`, `lpad`/`rpad`, `list_resize`, `format`/`printf` widths, `bar`): DuckDB builds such a
  value in one step that `conn.interrupt()` cannot stop, so the 10 s timeout alone cannot.

`precheck_sql` runs every check except catalog membership, so the workbench can refuse a query
before it opens a dataset; `validate_sql(..., allowed_tables=...)` then checks membership.

No FastAPI imports: raises `SqlGuardError` with a contract error code (`sql_forbidden` or
`sql_syntax_error`) and optional 1-based `line` / `column`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import duckdb

SqlGuardCode = Literal["sql_forbidden", "sql_syntax_error"]

ALLOWED_SELECT_LEADERS: frozenset[str] = frozenset({"select", "with", "describe", "desc", "show"})

# Strict allow-list for TABLE_FUNCTION AST nodes. Every external file/HTTP/extension/catalog
# table function (read_csv*, read_parquet*, parquet_*, read_json*, read_ndjson*, read_text,
# read_blob, read_xlsx, sniff_csv, glob, query, query_table, iceberg_*, delta_*, postgres_*,
# mysql_*, sqlite_*, st_read, load_aws_credentials, sql_auto_complete, duckdb_*, pragma_*, etc.)
# is rejected automatically by not appearing here.
ALLOWED_TABLE_FUNCTIONS: frozenset[str] = frozenset(
    {
        "generate_series",
        "pragma_table_info",
        "range",
        "unnest",
    }
)

# Forbidden scalar / expression functions (checked on every FUNCTION AST node).
FORBIDDEN_SCALAR_FUNCTIONS: frozenset[str] = frozenset(
    {
        "copy_database",
        "current_setting",
        "delta_scan",
        "duckdb_databases",
        "duckdb_dependencies",
        "duckdb_extensions",
        "duckdb_functions",
        "duckdb_logs",
        "duckdb_memory",
        "duckdb_secret_types",
        "duckdb_secrets",
        "duckdb_settings",
        "duckdb_tables",
        "duckdb_temporary_files",
        "duckdb_views",
        "getenv",
        "glob",
        "http_get",
        "http_post",
        "httpfs",
        "iceberg_metadata",
        "iceberg_scan",
        "load_aws_credentials",
        "mysql_query",
        "mysql_scan",
        "parquet_bloom_probe",
        "parquet_file_metadata",
        "parquet_kv_metadata",
        "parquet_metadata",
        "parquet_scan",
        "parquet_schema",
        "postgres_attach",
        "postgres_query",
        "postgres_scan",
        "pragma_database_list",
        "pragma_database_size",
        "pragma_metadata_info",
        "pragma_platform",
        "pragma_storage_info",
        "pragma_user_agent",
        "pragma_version",
        "query",
        "query_table",
        "read_blob",
        "read_csv",
        "read_csv_auto",
        "read_json",
        "read_json_auto",
        "read_json_objects",
        "read_json_objects_auto",
        "read_ndjson",
        "read_ndjson_auto",
        "read_ndjson_objects",
        "read_parquet",
        "read_text",
        "read_xlsx",
        "sniff_csv",
        "sql_auto_complete",
        "sqlite_attach",
        "sqlite_query",
        "sqlite_scan",
        "st_read",
        "which_secret",
    }
)

ALLOWED_SCHEMAS: frozenset[str] = frozenset({"", "main"})
_SYSTEM_VIEW_PREFIXES = ("duckdb_", "pragma_", "pg_", "information_schema")
_SYSTEM_VIEWS = frozenset(
    {"sqlite_master", "sqlite_schema", "sqlite_temp_master", "sqlite_temp_schema"}
)
_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_LINE_RE = re.compile(r"LINE\s+(\d+)\s*:", re.IGNORECASE)
_DOLLAR_TAG_RE = re.compile(r"\$[A-Za-z_0-9]*\$")

# Scalar functions whose output size is set by an argument. DuckDB builds such a value in one
# step that `conn.interrupt()` cannot stop (measured on DuckDB 2.0.1: `SELECT range(2000000000)`,
# `list_resize([1], 500000000)` and `repeat([1, 2, 3], 300000000)` ran for minutes after the
# interrupt, and `lpad('x', 2000000000, 'y')` for 16 s). Their size arguments must be integer
# literals, one call may produce at most `MAX_AMPLIFIER_SIZE` items, and the product over all such
# calls in one statement (which covers nesting, e.g. a `range()` in a lambda over another
# `range()`) at most `MAX_AMPLIFIER_PRODUCT`. The table-function forms (`FROM range(...)`) stream
# and stay interruptible, so they are not bounded here.
MAX_AMPLIFIER_SIZE = 1_000_000
MAX_AMPLIFIER_PRODUCT = 10_000_000
_SIZE_ARGUMENT: dict[str, int] = {
    "array_resize": 1,
    "list_resize": 1,
    "lpad": 1,
    "repeat": 1,
    "rpad": 1,
}
_SEQUENCE_FUNCTIONS = frozenset({"generate_series", "range"})
_FORMAT_FUNCTIONS = frozenset({"format", "printf"})
_BAR_WIDTH_ARGUMENT = 3  # bar(x, min, max[, width])
_FORMAT_SPEC_RE = re.compile(r"\{[^{}]*\}|%[^A-Za-z%]*")
_DIGITS_RE = re.compile(r"\d+")


class _DeferredCatalog:
    """Marker for `precheck_sql`: every check except membership in the dataset catalog."""

    def __repr__(self) -> str:
        return "DEFERRED_CATALOG"


DEFERRED_CATALOG: Any = _DeferredCatalog()

_PARSER_CONFIG: dict[str, Any] = {
    "enable_external_access": False,
    "autoload_known_extensions": False,
    "autoinstall_known_extensions": False,
}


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
        # Prefixed string literals: E'...', e'...', U&'...', B'...', X'...'
        if (ch in ("E", "e", "B", "b", "X", "x") and i + 1 < n and sql[i + 1] == "'") or (
            ch in ("U", "u") and i + 2 < n and sql[i + 1] == "&" and sql[i + 2] == "'"
        ):
            start = i
            i += 3 if ch in ("U", "u") else 2
            while i < n:
                if sql[i] == "\\":
                    i += 2
                    continue
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            tokens.append(SqlToken("string", sql[start:i], start, i))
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
        tokens.append(SqlToken("symbol", ch, i, i + 1))
        i += 1
    return tokens


def count_placeholders(sql: str) -> int:
    """Count `?` parameter placeholders outside string literals and SQL comments."""
    return sum(1 for tok in tokenize_sql(sql) if tok.kind == "symbol" and tok.value == "?")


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
                prefix_end = m.end()
                if prefix_end < len(text) and text[prefix_end] == " ":
                    prefix_end += 1
                # DuckDB elides the start of a long line ("LINE 1: ...tail"): no column then.
                if not text.startswith("...", prefix_end):
                    col = max(1, caret_pos - prefix_end + 1)
            break
    return line, col


def error_position(err_text: str, original_sql: str) -> tuple[int | None, int | None]:
    """1-based (line, column) of a DuckDB error on `original_sql.strip()`, in `original_sql`.

    The guard and the workbench run the stripped text, so leading blank lines and indentation
    of the first line are added back to report the position the user sees in the editor.
    """
    line, col = _parse_error_position(err_text)
    return shift_position(original_sql, line, col)


def shift_position(
    original_sql: str, line: int | None, col: int | None
) -> tuple[int | None, int | None]:
    """Map a position in `original_sql.strip()` back to `original_sql`."""
    if line is None:
        return None, col
    prefix = original_sql[: len(original_sql) - len(original_sql.lstrip())]
    if line == 1 and col is not None:
        col += len(prefix) - (prefix.rfind("\n") + 1)
    return line + prefix.count("\n"), col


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
        raise SqlGuardError("sql_syntax_error", "EXPLAIN requires a read-only SELECT statement.")
    return sql[tokens[idx].start :]


def _extract_statements(con: duckdb.DuckDBPyConnection, sql: str) -> list[duckdb.Statement]:
    try:
        return list(con.extract_statements(sql))
    except duckdb.Error as exc:
        err_text = str(exc)
        line, column = _parse_error_position(err_text)
        first_line = err_text.splitlines()[0] if err_text else "Invalid SQL syntax."
        raise SqlGuardError("sql_syntax_error", first_line, line=line, column=column) from exc
    except ValueError as exc:
        # DuckDB raises ValueError for unmapped statement types (e.g. `UPDATE EXTENSIONS`).
        raise SqlGuardError(
            "sql_forbidden",
            "Unsupported statement type is not permitted in the read-only SQL Workbench.",
        ) from exc


def _statement_type(stmt: duckdb.Statement) -> duckdb.StatementType:
    try:
        return stmt.type
    except ValueError as exc:
        raise SqlGuardError(
            "sql_forbidden",
            "Unsupported statement type is not permitted in the read-only SQL Workbench.",
        ) from exc


def _serialize_ast(con: duckdb.DuckDBPyConnection, sql: str) -> dict[str, Any]:
    raw = con.execute("SELECT json_serialize_sql(?)", [sql]).fetchone()
    if raw is None or not raw[0]:
        raise SqlGuardError("sql_forbidden", "Could not inspect SQL AST.")
    parsed: dict[str, Any] = json.loads(raw[0])
    if parsed.get("error"):
        msg = str(parsed.get("error_message") or "Query form is not permitted.")
        raise SqlGuardError("sql_forbidden", msg)
    return parsed


def _span_starts_quoted_or_literal(sql: str, loc: Any, length: Any) -> bool:
    if not isinstance(loc, int) or not isinstance(length, int) or loc < 0 or loc >= len(sql):
        return False
    snippet = sql[loc : loc + max(length, 1)].lstrip()
    if not snippet:
        return False
    ch = snippet[0]
    if ch in ("'", '"', "$"):
        return True
    if len(snippet) >= 2 and ch in ("E", "e", "B", "b", "X", "x") and snippet[1] == "'":
        return True
    if len(snippet) >= 3 and ch in ("U", "u") and snippet[1:3] == "&'":
        return True
    return False


def _not_in_catalog(name: str, allowed_tables: frozenset[str] | None) -> bool:
    if allowed_tables is None or allowed_tables is DEFERRED_CATALOG:
        return False
    return name.lower() not in allowed_tables


def _integer_literal(arg: Any) -> int | None:
    """The value of an integer literal argument (`5`, `-5`, `1e6`), else None."""
    expr = arg.get("expression") if isinstance(arg, dict) else None
    if not isinstance(expr, dict) or expr.get("class") != "CONSTANT":
        return None
    literal = expr.get("literal")
    if not isinstance(literal, dict) or literal.get("kind") not in ("INTEGER", "NUMERIC"):
        return None
    try:
        value = Decimal(str(literal.get("text")))
    except InvalidOperation:
        return None
    if not value.is_finite() or value != value.to_integral_value():
        return None
    return int(value)


def _string_literal(arg: Any) -> str | None:
    expr = arg.get("expression") if isinstance(arg, dict) else None
    if not isinstance(expr, dict) or expr.get("class") != "CONSTANT":
        return None
    literal = expr.get("literal")
    if not isinstance(literal, dict) or literal.get("kind") != "STRING":
        return None
    return str(literal.get("text") or "")


def _too_large(fn_name: str, detail: str) -> SqlGuardError:
    return SqlGuardError(
        "sql_forbidden",
        f"{fn_name}() {detail} In the SQL Workbench its size must be an integer literal of at "
        f"most {MAX_AMPLIFIER_SIZE:,}; use the table function FROM range(...) for long sequences.",
    )


def _amplifier_size(fn_name: str, args: list[Any]) -> int | None:
    """Items one call can produce, None for a function that is not size-controlled.

    Raises `SqlGuardError` when the size is not an integer literal within the bound.
    """
    if fn_name in _SEQUENCE_FUNCTIONS:
        values = [_integer_literal(a) for a in args]
        if not 1 <= len(values) <= 3 or any(v is None for v in values):
            raise _too_large(fn_name, "needs integer literal bounds.")
        ints = [int(v) for v in values if v is not None]
        start, stop = (0, ints[0]) if len(ints) == 1 else (ints[0], ints[1])
        step = ints[2] if len(ints) == 3 else 1
        span = abs(stop - start) // max(abs(step), 1) + 1
        if span > MAX_AMPLIFIER_SIZE:
            raise _too_large(fn_name, "would produce too many values.")
        return span
    if fn_name in _SIZE_ARGUMENT:
        index = _SIZE_ARGUMENT[fn_name]
        size = _integer_literal(args[index]) if len(args) > index else None
        if size is None:
            raise _too_large(fn_name, "needs an integer literal size.")
        if abs(size) > MAX_AMPLIFIER_SIZE:
            raise _too_large(fn_name, "would produce too large a value.")
        return max(abs(size), 1)
    if fn_name in _FORMAT_FUNCTIONS:
        fmt = _string_literal(args[0]) if args else None
        if fmt is None:
            raise SqlGuardError(
                "sql_forbidden", f"{fn_name}() needs a string literal format in the SQL Workbench."
            )
        widest = 1
        for spec in _FORMAT_SPEC_RE.findall(fmt):
            if "*" in spec:
                raise SqlGuardError(
                    "sql_forbidden", f"{fn_name}() widths taken from arguments are not permitted."
                )
            for digits in _DIGITS_RE.findall(spec):
                widest = max(widest, int(digits[:9]) if len(digits) <= 9 else 10**9)
        if widest > MAX_AMPLIFIER_SIZE:
            raise _too_large(fn_name, "has a field width that is too large.")
        return widest
    if fn_name == "bar" and len(args) > _BAR_WIDTH_ARGUMENT:
        width = _integer_literal(args[_BAR_WIDTH_ARGUMENT])
        if width is None:
            raise _too_large(fn_name, "needs an integer literal width.")
        if abs(width) > MAX_AMPLIFIER_SIZE:
            raise _too_large(fn_name, "has a width that is too large.")
        return max(abs(width), 1)
    return None


def _check_amplifiers(node: Any) -> int:
    """Validate every size-controlled scalar call; return the product of their sizes."""
    product = 1
    if isinstance(node, list):
        for item in node:
            product *= _check_amplifiers(item)
            _check_product(product)
        return product
    if not isinstance(node, dict):
        return product
    children: dict[str, Any] = node
    if node.get("type") == "TABLE_FUNCTION" and isinstance(node.get("function"), dict):
        # The streamed table function itself is not bounded; its arguments are.
        children = {k: v for k, v in node.items() if k != "function"}
        product *= _check_amplifiers(node["function"].get("arguments") or [])
        _check_product(product)
    elif node.get("class") == "FUNCTION":
        name = str(node.get("function_name") or "").lower()
        size = _amplifier_size(name, list(node.get("arguments") or []))
        if size is not None:
            product *= size
            _check_product(product)
    for value in children.values():
        product *= _check_amplifiers(value)
        _check_product(product)
    return product


def _check_product(product: int) -> None:
    if product > MAX_AMPLIFIER_PRODUCT:
        raise SqlGuardError(
            "sql_forbidden",
            "Together the range(), repeat(), pad, resize and format calls in this query could "
            f"build more than {MAX_AMPLIFIER_PRODUCT:,} items; use FROM range(...) instead.",
        )


def _validate_base_table(
    node: dict[str, Any],
    *,
    sql: str,
    cte_names: frozenset[str],
    allowed_tables: frozenset[str] | None,
) -> None:
    catalog = str(node.get("catalog_name") or "")
    schema = str(node.get("schema_name") or "")
    table = str(node.get("table_name") or "")
    low_table = table.lower()

    if catalog:
        raise SqlGuardError(
            "sql_forbidden",
            f"Cross-catalog reference '{catalog}' is not permitted.",
        )
    if schema.lower() not in ALLOWED_SCHEMAS:
        raise SqlGuardError(
            "sql_forbidden",
            f"Schema '{schema}' is not permitted in the read-only SQL Workbench.",
        )
    if not schema and low_table in cte_names:
        return

    # Always reject string-literal replacement scans (e.g. 'secret.csv', $$x.csv$$, E'x.csv').
    loc = node.get("query_location")
    length = node.get("query_location_length")
    if allowed_tables is not None:
        if allowed_tables is not DEFERRED_CATALOG and low_table not in allowed_tables:
            raise SqlGuardError(
                "sql_forbidden",
                f"Table or view '{table}' is not in the active dataset catalog.",
            )
        if _span_starts_quoted_or_literal(sql, loc, length) and sql[loc : loc + 1] != '"':
            raise SqlGuardError(
                "sql_forbidden",
                "String literals are not permitted in table position.",
            )
        return

    # Offline validation (no catalog): reject any non-identifier name or quoted/literal table ref
    # (catches quoted-identifier replacement scans such as `FROM "secret.csv"` and `FROM "C:/x"`).
    if not _SAFE_IDENT_RE.fullmatch(table) or _span_starts_quoted_or_literal(sql, loc, length):
        raise SqlGuardError(
            "sql_forbidden",
            f"File or quoted-identifier scan '{table}' is not permitted in table position.",
        )
    # ...and DuckDB's built-in catalog views (`duckdb_settings`, `sqlite_master`, ...), which
    # resolve without a schema; with a catalog they are simply not in it.
    if low_table.startswith(_SYSTEM_VIEW_PREFIXES) or low_table in _SYSTEM_VIEWS:
        raise SqlGuardError(
            "sql_forbidden",
            f"System catalog view '{table}' is not permitted in the read-only SQL Workbench.",
        )


def _validate_table_function(
    node: dict[str, Any],
    *,
    sql: str,
    cte_names: frozenset[str],
    allowed_tables: frozenset[str] | None,
) -> None:
    fn = node.get("function")
    if not isinstance(fn, dict):
        raise SqlGuardError("sql_forbidden", "Malformed table function.")
    fn_name = str(fn.get("function_name") or "").lower()
    catalog = str(fn.get("catalog") or "")
    schema = str(fn.get("schema") or "")
    if catalog or schema.lower() not in ALLOWED_SCHEMAS:
        raise SqlGuardError(
            "sql_forbidden",
            f"External table function '{fn_name}' is not permitted.",
        )
    if fn_name not in ALLOWED_TABLE_FUNCTIONS:
        raise SqlGuardError(
            "sql_forbidden",
            f"Table function '{fn_name}()' is not permitted in the read-only SQL Workbench.",
        )
    if fn_name == "pragma_table_info":
        args = fn.get("arguments") or []
        if len(args) != 1:
            raise SqlGuardError("sql_forbidden", "pragma_table_info expects one table name.")
        expr = args[0].get("expression") if isinstance(args[0], dict) else None
        lit = expr.get("literal") if isinstance(expr, dict) else None
        text = str(lit.get("text") or "") if isinstance(lit, dict) else ""
        if not _SAFE_IDENT_RE.fullmatch(text):
            raise SqlGuardError(
                "sql_forbidden",
                "pragma_table_info accepts only a plain table or view identifier.",
            )
        if _not_in_catalog(text, allowed_tables):
            raise SqlGuardError(
                "sql_forbidden",
                f"Table or view '{text}' is not in the active dataset catalog.",
            )
        return
    # Walk arguments of allowed table functions (e.g. subqueries or scalar calls inside unnest).
    for arg in fn.get("arguments") or []:
        _walk_ast(arg, sql=sql, cte_names=cte_names, allowed_tables=allowed_tables)


def _validate_show_ref(
    node: dict[str, Any],
    *,
    sql: str,
    cte_names: frozenset[str],
    allowed_tables: frozenset[str] | None,
) -> None:
    show_type = str(node.get("show_type") or "")
    if show_type in ("DESCRIBE", "SHOW"):  # DESCRIBE <t>, DESC <t>, SHOW <t>
        query = node.get("query")
        if query is not None:
            _walk_ast(query, sql=sql, cte_names=cte_names, allowed_tables=allowed_tables)
        else:
            tname = str(node.get("table_name") or "")
            if not _SAFE_IDENT_RE.fullmatch(tname):
                raise SqlGuardError(
                    "sql_forbidden",
                    f"DESCRIBE target '{tname}' is not permitted.",
                )
            if _not_in_catalog(tname, allowed_tables):
                raise SqlGuardError(
                    "sql_forbidden",
                    f"Table or view '{tname}' is not in the active dataset catalog.",
                )
        return
    if show_type == "SHOW_SPECIAL":
        tname = str(node.get("table_name") or "")
        # Allow strictly `SHOW TABLES`; reject `SHOW DATABASES` (leaks paths) & `SHOW ALL TABLES`.
        if tname != '"tables"':
            raise SqlGuardError(
                "sql_forbidden",
                "Only SHOW TABLES or SHOW <table> is permitted.",
            )
        return
    raise SqlGuardError("sql_forbidden", f"SHOW form '{show_type}' is not permitted.")


def _walk_ast(
    node: Any,
    *,
    sql: str,
    cte_names: frozenset[str],
    allowed_tables: frozenset[str] | None,
) -> None:
    if isinstance(node, list):
        for item in node:
            _walk_ast(item, sql=sql, cte_names=cte_names, allowed_tables=allowed_tables)
        return
    if not isinstance(node, dict):
        return

    node_type = node.get("type")
    node_class = node.get("class")

    # Collect CTE names defined at this query node so they are recognized as non-base tables.
    local_ctes = cte_names
    cte_map = node.get("cte_map")
    if isinstance(cte_map, dict) and isinstance(cte_map.get("map"), list):
        new_names: set[str] = set(cte_names)
        for entry in cte_map["map"]:
            if isinstance(entry, dict) and isinstance(entry.get("key"), str):
                # Walk CTE body with CTEs visible up to this point (plus self for RECURSIVE).
                new_names.add(entry["key"].lower())
                _walk_ast(
                    entry.get("value"),
                    sql=sql,
                    cte_names=frozenset(new_names),
                    allowed_tables=allowed_tables,
                )
        local_ctes = frozenset(new_names)

    if node_type == "BASE_TABLE":
        _validate_base_table(node, sql=sql, cte_names=local_ctes, allowed_tables=allowed_tables)
        return

    if node_type == "TABLE_FUNCTION":
        _validate_table_function(node, sql=sql, cte_names=local_ctes, allowed_tables=allowed_tables)
        return

    if node_type == "SHOW_REF":
        _validate_show_ref(node, sql=sql, cte_names=local_ctes, allowed_tables=allowed_tables)
        return

    if node_class == "FUNCTION" and node_type == "FUNCTION":
        fn_name = str(node.get("function_name") or "").lower()
        catalog = str(node.get("catalog") or "")
        schema = str(node.get("schema") or "")
        if catalog or schema.lower() not in ALLOWED_SCHEMAS:
            raise SqlGuardError(
                "sql_forbidden",
                f"External function '{fn_name}()' is not permitted.",
            )
        if fn_name in FORBIDDEN_SCALAR_FUNCTIONS:
            raise SqlGuardError(
                "sql_forbidden",
                f"Function '{fn_name}()' is not permitted in the read-only SQL Workbench.",
            )

    for key, value in node.items():
        if key == "cte_map":
            continue
        _walk_ast(value, sql=sql, cte_names=local_ctes, allowed_tables=allowed_tables)


def precheck_sql(sql: str) -> str:
    """Every `validate_sql` check except membership in the dataset catalog.

    The workbench runs this before it opens the dataset, so a forbidden or malformed query is
    refused without touching any database; `validate_sql(..., allowed_tables=...)` then runs on
    the dataset's own catalog.
    """
    return validate_sql(sql, allowed_tables=DEFERRED_CATALOG)


def validate_sql(
    sql: str,
    *,
    allowed_tables: Collection[str] | None = None,
    _allow_explain: bool = True,
) -> str:
    """Validate a read-only SQL Workbench query and return the stripped SQL string.

    Enforces API.md Wave 6 pin 4b:
    - Non-empty, single statement (via DuckDB's `extract_statements`).
    - Statement allow-list: `SELECT`, `WITH ... SELECT`, `DESCRIBE` (`DESC`), `SHOW` (`SHOW TABLES`
      or `SHOW <table>`), and `EXPLAIN` / `EXPLAIN ANALYZE` of an allowed read-only query.
      No `PRAGMA` statements are permitted.
    - Walks `json_serialize_sql()` AST to enforce the table-function allow-list, reject
      string-literal and quoted-identifier replacement scans (and enforce `allowed_tables`
      catalog membership when supplied), and block forbidden scalar functions.
    """
    try:
        return _validate(sql.strip(), allowed_tables=allowed_tables, allow_explain=_allow_explain)
    except SqlGuardError as exc:
        exc.line, exc.column = shift_position(sql, exc.line, exc.column)
        raise


def _validate(
    stripped: str,
    *,
    allowed_tables: Collection[str] | None,
    allow_explain: bool,
) -> str:
    if not stripped:
        raise SqlGuardError("sql_syntax_error", "SQL query cannot be empty.")

    tokens = tokenize_sql(stripped)
    if not tokens:
        raise SqlGuardError("sql_syntax_error", "SQL query contains no executable statement.")

    normalized_allowed: frozenset[str] | None
    if allowed_tables is None or allowed_tables is DEFERRED_CATALOG:
        normalized_allowed = allowed_tables
    else:
        normalized_allowed = frozenset(name.lower() for name in allowed_tables)

    con = duckdb.connect(":memory:", config=_PARSER_CONFIG)
    try:
        statements = _extract_statements(con, stripped)
        if len(statements) == 0:
            raise SqlGuardError("sql_syntax_error", "SQL query contains no executable statement.")
        if len(statements) > 1:
            raise SqlGuardError(
                "sql_forbidden",
                "Only a single SQL statement is permitted per request.",
            )

        stmt_type = _statement_type(statements[0])
        if stmt_type == duckdb.StatementType.EXPLAIN:
            if not allow_explain:
                raise SqlGuardError("sql_forbidden", "Nested EXPLAIN statements are not permitted.")
            inner_sql = _strip_explain_prefix(stripped, tokens)
            validate_sql(inner_sql, allowed_tables=normalized_allowed, _allow_explain=False)
            return stripped

        if stmt_type != duckdb.StatementType.SELECT:
            raise SqlGuardError(
                "sql_forbidden",
                f"Statement type {stmt_type.name} is not permitted in the read-only SQL Workbench.",
            )

        if tokens[0].kind != "word" or tokens[0].value.lower() not in ALLOWED_SELECT_LEADERS:
            raise SqlGuardError(
                "sql_forbidden",
                "Only SELECT, WITH, DESCRIBE, SHOW, and EXPLAIN statements are permitted.",
            )

        # Reject quoted-identifier or string-literal targets directly after DESCRIBE/DESC/SHOW
        # (json_serialize_sql drops query_location on synthesized SHOW_REF -> BASE_TABLE nodes).
        if (
            tokens[0].value.lower() in ("describe", "desc", "show")
            and len(tokens) >= 2
            and tokens[1].kind in ("string", "quoted_ident")
        ):
            if normalized_allowed is None or tokens[1].kind == "string":
                raise SqlGuardError(
                    "sql_forbidden",
                    "File or quoted-identifier scans after DESCRIBE/SHOW are not permitted.",
                )

        ast = _serialize_ast(con, stripped)
        _walk_ast(
            ast,
            sql=stripped,
            cte_names=frozenset(),
            allowed_tables=normalized_allowed,
        )
        _check_amplifiers(ast)
        return stripped
    finally:
        con.close()
