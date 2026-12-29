"""Strict SQLGlot AST allowlist parser for DuckDB analytical verification.

Defenses:
- Positive class-based allowlist for ALL `exp.Func` nodes (fixes `issubclass(exp.Func, exp.Condition)` bypass!)
- Rejects `WITH RECURSIVE`, schema-qualified functions (`exp.Dot`), DDL/DML/commands, external readers
- Lexical scope checks preventing CTEs from shadowing approved tables or disabling outer column checks
- Parsing is defense-in-depth; queries ALSO execute in an isolated locked-down DuckDB subprocess.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from axiara.core.errors import ValidationError

MAX_SQL_LENGTH = 8192

# STRICT positive allowlist of exact SQLGlot function classes permitted in analytical SQL.
# Any exp.Func subclass NOT listed here (e.g., ReadCSV, CurrentUser, CurrentVersion, Repeat,
# Pad, RegexpLike, Anonymous, etc.) is REJECTED.
_ALLOWED_FUNC_CLASSES: tuple[type[exp.Expression], ...] = (
    exp.Abs,
    exp.Avg,
    exp.Case,
    exp.Ceil,
    exp.Coalesce,
    exp.Concat,
    exp.Count,
    exp.CountIf,
    exp.DateTrunc,
    exp.Day,
    exp.Extract,
    exp.Floor,
    exp.Greatest,
    exp.If,
    exp.Least,
    exp.Length,
    exp.Lower,
    exp.Max,
    exp.Min,
    exp.Month,
    exp.Nullif,
    exp.Round,
    exp.Sum,
    exp.Trim,
    exp.Upper,
    exp.Year,
    exp.Cast,
    exp.TryCast,
)

# Safe comparison/boolean/arithmetic operators (NOT exp.Func!)
_ALLOWED_OPERATOR_CLASSES: tuple[type[exp.Expression], ...] = (
    exp.EQ,
    exp.NEQ,
    exp.LT,
    exp.LTE,
    exp.GT,
    exp.GTE,
    exp.And,
    exp.Or,
    exp.Not,
    exp.Is,
    exp.In,
    exp.Between,
    exp.Null,
    exp.Boolean,
    exp.Add,
    exp.Sub,
    exp.Mul,
    exp.Div,
    exp.IntDiv,
    exp.Mod,
    exp.Neg,
    exp.Paren,
    exp.Like,
    exp.ILike,
    exp.Exists,
)

FORBIDDEN_NODE_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
    exp.Copy,
    exp.Pragma,
    exp.Set,
    exp.Merge,
    exp.TruncateTable,
    exp.Grant,
    exp.Revoke,
    exp.Use,
    exp.LoadData,
    exp.Attach,
    exp.Detach,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Into,
    exp.Dot,
)

FORBIDDEN_TABLE_FUNCTION_SUBSTRINGS = (
    "read_",
    "glob",
    "parquet",
    "csv",
    "json",
    "http",
    "s3",
    "azure",
    "gcs",
    "sqlite",
    "postgres",
    "mysql",
    "duckdb_",
    "pragma_",
    "information_schema",
    "pg_catalog",
    "system",
    "getenv",
    "install",
    "load",
)


@dataclass(frozen=True)
class ValidatedSqlQuery:
    normalized_sql: str
    referenced_tables: tuple[str, ...]
    referenced_columns: tuple[str, ...]
    cte_names: tuple[str, ...]
    functions_used: tuple[str, ...]


def validate_readonly_sql(
    sql: str,
    *,
    allowed_tables: set[str],
    allowed_columns: dict[str, set[str]],
    dialect: str = "duckdb",
) -> ValidatedSqlQuery:
    """Validate single read-only SELECT/CTE over strictly allowlisted tables, columns, and functions."""
    if not isinstance(sql, str) or not sql.strip():
        raise ValidationError("SQL_EMPTY", "SQL query cannot be empty")
    if len(sql) > MAX_SQL_LENGTH:
        raise ValidationError("SQL_TOO_LONG", f"SQL query exceeds {MAX_SQL_LENGTH} characters")

    try:
        statements = sqlglot.parse(sql, read=dialect)
    except Exception as exc:
        raise ValidationError("SQL_PARSE_ERROR", "SQL query failed syntax parsing") from exc

    non_empty = [s for s in statements if s is not None]
    if len(non_empty) != 1:
        raise ValidationError("SQL_MULTIPLE_STATEMENTS", "Exactly one SQL statement is permitted")

    stmt = non_empty[0]
    if not isinstance(stmt, (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery)):
        raise ValidationError("SQL_NON_SELECT", "Only read-only SELECT/CTE queries are permitted")

    # 1. Walk entire AST enforcing forbidden constructs, WITH RECURSIVE, and strict exp.Func allowlist
    functions_used: set[str] = set()
    for node in stmt.walk():
        if isinstance(node, FORBIDDEN_NODE_TYPES):
            raise ValidationError("SQL_FORBIDDEN_CONSTRUCT", f"Disallowed SQL construct: {type(node).__name__}")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise ValidationError("SQL_RECURSIVE_CTE_DENIED", "WITH RECURSIVE CTEs are not permitted")
        if isinstance(node, (exp.Parameter, exp.Placeholder)):
            raise ValidationError("SQL_UNBOUND_PARAMETER", "Unbound SQL placeholders are not permitted")
        if isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count):
            raise ValidationError("SQL_WILDCARD_DISALLOWED", "Explicit column references are required (only COUNT(*) allowed)")
        if isinstance(node, exp.Func):
            if isinstance(node, _ALLOWED_OPERATOR_CLASSES):
                continue
            if not isinstance(node, _ALLOWED_FUNC_CLASSES):
                fname = node.sql_name().lower() if hasattr(node, "sql_name") else type(node).__name__.lower()
                raise ValidationError("SQL_UNAPPROVED_FUNCTION", f"Function '{fname}' is not in the strict allowlist")
            functions_used.add(node.sql_name().lower())

    # 2. Collect top-level/scoped CTE names and forbid shadowing approved tables!
    allowed_tables_lc = {t.lower() for t in allowed_tables}
    cte_names: set[str] = set()
    for cte in stmt.find_all(exp.CTE):
        alias = (cte.alias or "").lower()
        if not alias:
            continue
        if alias in allowed_tables_lc:
            raise ValidationError("SQL_CTE_SHADOWS_TABLE", f"CTE '{alias}' cannot shadow approved table")
        cte_names.add(alias)

    # 3. Validate EVERY exp.Table reference (no cross-schema, no table functions, no unapproved tables)
    referenced_tables: set[str] = set()
    cols_by_table_lc = {t.lower(): {c.lower() for c in cs} for t, cs in allowed_columns.items()}
    all_allowed_cols_lc: set[str] = set().union(*cols_by_table_lc.values()) if cols_by_table_lc else set()

    for tbl in stmt.find_all(exp.Table):
        if tbl.db or tbl.catalog:
            raise ValidationError("SQL_CROSS_SCHEMA_DENIED", "Schema/catalog-qualified table names are denied")
        tname = (tbl.name or "").lower()
        if not tname:
            raise ValidationError("SQL_ANONYMOUS_TABLE", "Table expressions/functions are not permitted")
        if any(sub in tname for sub in FORBIDDEN_TABLE_FUNCTION_SUBSTRINGS):
            raise ValidationError("SQL_FORBIDDEN_TABLE", f"Table '{tname}' is forbidden")
        if tname not in cte_names:
            if tname not in allowed_tables_lc:
                raise ValidationError("SQL_UNAPPROVED_TABLE", f"Table '{tname}' is not in the approved snapshot allowlist")
            referenced_tables.add(tname)

    # 4. Validate columns per SELECT scope (prevents inner CTE/alias from shadowing outer table!)
    referenced_columns: set[str] = set()
    for select_node in stmt.find_all(exp.Select):
        local_aliases: dict[str, str] = {}
        local_output_aliases: set[str] = set()

        for src in select_node.find_all(exp.Table):
            # Only inspect direct FROM / JOIN tables belonging to THIS select_node
            if src.find_ancestor(exp.Select) is not select_node:
                continue
            tname = (src.name or "").lower()
            alias = (src.alias or tname).lower()
            local_aliases[alias] = tname

        for proj in select_node.expressions:
            if isinstance(proj, exp.Alias) and proj.alias:
                local_output_aliases.add(proj.alias.lower())

        for col in select_node.find_all(exp.Column):
            if col.find_ancestor(exp.Select) is not select_node:
                continue
            cname = col.name.lower()
            t_qual = col.table.lower() if col.table else ""
            if t_qual:
                if t_qual not in local_aliases:
                    raise ValidationError("SQL_UNKNOWN_TABLE_ALIAS", f"Unknown table qualifier '{t_qual}'")
                real_tbl = local_aliases[t_qual]
                if real_tbl in cols_by_table_lc:
                    if cname not in cols_by_table_lc[real_tbl]:
                        raise ValidationError("SQL_UNAPPROVED_COLUMN", f"Column '{t_qual}.{cname}' is not allowlisted")
                elif real_tbl not in cte_names:
                    raise ValidationError("SQL_UNAPPROVED_TABLE", f"Qualifier '{t_qual}' does not refer to an approved table")
                referenced_columns.add(cname)
            else:
                if cname not in all_allowed_cols_lc and cname not in local_output_aliases:
                    raise ValidationError("SQL_UNAPPROVED_COLUMN", f"Column '{cname}' is not in the approved schema")
                referenced_columns.add(cname)

    normalized = stmt.sql(dialect=dialect)
    return ValidatedSqlQuery(
        normalized_sql=normalized,
        referenced_tables=tuple(sorted(referenced_tables)),
        referenced_columns=tuple(sorted(referenced_columns)),
        cte_names=tuple(sorted(cte_names)),
        functions_used=tuple(sorted(functions_used)),
    )
