"""MySQL access, schema discovery, and read-only SQL validation."""

from __future__ import annotations

import re
import time
from typing import Any

import mysql.connector
from mysql.connector import MySQLConnection
from sqlglot import exp, parse
from sqlglot.errors import ParseError


class SQLGuardError(ValueError):
    """Raised when SQL does not satisfy QueryMate's read-only policy."""


BLOCKED_NODE_NAMES = {
    "Alter",
    "Attach",
    "Command",
    "Create",
    "Delete",
    "Drop",
    "Execute",
    "Insert",
    "Into",
    "LoadData",
    "Lock",
    "Merge",
    "Pragma",
    "Set",
    "Transaction",
    "TruncateTable",
    "Update",
    "UserVariable",
}
BLOCKED_FUNCTIONS = {
    "BENCHMARK",
    "GET_LOCK",
    "LOAD_FILE",
    "RELEASE_LOCK",
    "SLEEP",
}


def connect_to_mysql(
    host: str,
    port: int,
    user: str,
    password: str,
    database: str | None = None,
) -> MySQLConnection:
    """Connect to a local or user-selected MySQL database."""
    return mysql.connector.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        connection_timeout=5,
    )


def discover_databases(connection: MySQLConnection) -> list[str]:
    """Return databases visible to the configured MySQL user."""
    cursor = connection.cursor()
    try:
        cursor.execute("SHOW DATABASES")
        database_rows = cursor.fetchall()
        database_names = []
        for row in database_rows:
            database_names.append(str(row[0]))
        return database_names
    finally:
        cursor.close()


def get_schema(
    connection: MySQLConnection, database: str
) -> list[dict[str, Any]]:
    """Read table names, approximate row counts, and column types."""
    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute(
            """
            SELECT TABLE_NAME AS table_name,
                   COALESCE(TABLE_ROWS, 0) AS approximate_rows
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = %s
            ORDER BY TABLE_NAME
            """,
            (database,),
        )
        tables = cursor.fetchall()
        cursor.execute(
            """
            SELECT TABLE_NAME AS table_name,
                   COLUMN_NAME AS column_name,
                   COLUMN_TYPE AS column_type
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = %s
            ORDER BY TABLE_NAME, ORDINAL_POSITION
            """,
            (database,),
        )
        columns = cursor.fetchall()
    finally:
        cursor.close()
        connection.rollback()

    columns_by_table: dict[str, list[dict[str, str]]] = {}
    for column in columns:
        table_name = column["table_name"]
        if table_name not in columns_by_table:
            columns_by_table[table_name] = []

        column_details = {
            "name": column["column_name"],
            "type": column["column_type"],
        }
        columns_by_table[table_name].append(column_details)

    schema = []
    for table in tables:
        table_details = {
            "name": table["table_name"],
            "approx_rows": int(table["approximate_rows"] or 0),
            "columns": columns_by_table.get(table["table_name"], []),
        }
        schema.append(table_details)
    return schema


def validate_read_only_sql(sql: str) -> str:
    """Allow one SELECT/WITH query, then add a default row limit if needed."""
    if not sql or not sql.strip():
        raise SQLGuardError("Enter a SQL query before running it.")

    try:
        parsed_statements = parse(sql, read="mysql")
    except ParseError as error:
        raise SQLGuardError(f"SQL could not be parsed: {error}") from error

    parsed = []
    for statement in parsed_statements:
        if statement is not None:
            parsed.append(statement)

    has_semicolon = False
    statements = []
    for statement in parsed:
        if isinstance(statement, exp.Semicolon):
            has_semicolon = True
        else:
            statements.append(statement)

    if len(statements) != 1:
        raise SQLGuardError("Only one SQL statement can be run at a time.")

    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise SQLGuardError("Only SELECT and WITH queries are allowed.")

    for node in tree.walk():
        if node.__class__.__name__ in BLOCKED_NODE_NAMES:
            raise SQLGuardError("This query contains a blocked SQL operation.")

        if isinstance(node, exp.Func) and node.name.upper() in BLOCKED_FUNCTIONS:
            raise SQLGuardError("This query uses a blocked MySQL function.")

        if node.args.get("lock"):
            raise SQLGuardError("Locking reads are not allowed.")

    if re.search(r":=|@[A-Za-z_]", sql):
        raise SQLGuardError("SQL variables and assignments are not allowed.")

    if tree.args.get("limit") is None:
        # Add a default cap so an unbounded query cannot return every row.
        tree.set("limit", exp.Limit(expression=exp.Literal.number(100)))
        safe_sql = tree.sql(dialect="mysql")
        return f"{safe_sql};" if has_semicolon else safe_sql
    return sql.strip()


def run_query(
    connection: MySQLConnection, sql: str
) -> tuple[list[dict[str, Any]], list[str], float]:
    """Run a guarded query inside a read-only transaction."""
    safe_sql = validate_read_only_sql(sql)
    cursor = connection.cursor(dictionary=True)
    transaction_started = False
    start = time.perf_counter()
    try:
        # Keep the transaction read-only even after the SQL parser check.
        connection.start_transaction(readonly=True)
        transaction_started = True
        cursor.execute(safe_sql)
        rows = cursor.fetchall()
        columns = list(cursor.column_names)
        elapsed_ms = (time.perf_counter() - start) * 1000
        return rows, columns, elapsed_ms
    finally:
        if transaction_started:
            connection.rollback()
        cursor.close()
