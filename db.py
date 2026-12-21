"""MySQL access, schema discovery, and read-only SQL validation."""

from __future__ import annotations

import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

import certifi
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
TIDB_NOOP_SETTING = "SET SESSION tidb_enable_noop_functions = ON;"
SYSTEM_CA_BUNDLE = Path("/etc/ssl/certs/ca-certificates.crt")


def is_tidb_cloud_host(host: str) -> bool:
    """Return whether a hostname belongs to TiDB Cloud."""
    normalized_host = host.strip().rstrip(".").lower()
    return normalized_host == "tidbcloud.com" or normalized_host.endswith(
        ".tidbcloud.com"
    )


def _resolve_ca_bundle(configured_ca: str | None) -> tuple[str | None, str | None]:
    """Find an existing CA bundle, returning any temporary PEM file to clean up."""
    ca_candidates = (
        os.getenv("DB_SSL_CA"),
        os.getenv("TIDB_SSL_CA"),
        configured_ca,
    )
    for ca_candidate in ca_candidates:
        if not ca_candidate:
            continue
        if "-----BEGIN CERTIFICATE-----" in ca_candidate:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".pem", delete=False
            ) as ca_file:
                ca_file.write(ca_candidate)
                temporary_path = ca_file.name
            if Path(temporary_path).is_file():
                return temporary_path, temporary_path
            os.unlink(temporary_path)
            continue

        ca_path = Path(ca_candidate).expanduser()
        if ca_path.is_file():
            return str(ca_path), None

    if SYSTEM_CA_BUNDLE.is_file():
        return str(SYSTEM_CA_BUNDLE), None

    certifi_ca_bundle = Path(certifi.where())
    if certifi_ca_bundle.is_file():
        return str(certifi_ca_bundle), None

    return None, None


def connect_to_mysql(
    host: str,
    port: int,
    user: str,
    password: str,
    database: str | None = None,
    ssl_ca: str | None = None,
) -> MySQLConnection:
    """Connect to MySQL or TiDB Cloud and prepare TiDB's compatibility mode."""
    tidb_cloud = is_tidb_cloud_host(host)
    connection_options: dict[str, Any] = {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "database": database,
        "connection_timeout": 5,
    }
    ca_file_path: str | None = None
    if tidb_cloud:
        ca_bundle, ca_file_path = _resolve_ca_bundle(ssl_ca)
        connection_options.update(
            {
                "ssl_verify_cert": True,
                "ssl_verify_identity": True,
                "tls_versions": ["TLSv1.2", "TLSv1.3"],
            }
        )
        if ca_bundle is not None:
            connection_options["ssl_ca"] = ca_bundle

    try:
        connection = mysql.connector.connect(**connection_options)
    finally:
        if ca_file_path is not None:
            os.unlink(ca_file_path)

    if not tidb_cloud:
        return connection

    try:
        cursor = connection.cursor()
        try:
            cursor.execute(TIDB_NOOP_SETTING)
        finally:
            cursor.close()
    except Exception:
        connection.close()
        raise

    return connection


def _redact_sensitive_error_details(message: str) -> str:
    """Hide credentials and connection strings included in exception text."""
    message = re.sub(
        r"(?i)\b(?:jdbc:)?(?:mysql|mariadb|tidb)(?:\+\w+)?://\S+",
        "[redacted database connection string]",
        message,
    )
    message = re.sub(
        r"(?i)\bmysql\.connector\.connect\s*\([^)]*\)",
        "[redacted database connection details]",
        message,
    )
    return re.sub(
        r"(?i)\b([\w.-]*(?:password|passwd|pwd|secret|token))\s*([=:])\s*"
        r"(?:'[^']*'|\"[^\"]*\"|[^,\s;]+)",
        r"\1\2[redacted]",
        message,
    )


def database_error_message(exc: Exception) -> str:
    """Return a readable database error without exposing connection secrets."""
    message = str(exc).strip()
    if not message:
        return exc.__class__.__name__

    if isinstance(exc, mysql.connector.Error):
        lower_message = message.lower()
        if getattr(exc, "errno", None) == 1045 or getattr(
            exc, "sqlstate", None
        ) == "28000":
            return (
                "Database credentials were rejected. Verify DB_USER and "
                "DB_PASSWORD."
            )
        if getattr(exc, "errno", None) == 1049:
            return (
                "The configured database was not found. Verify DB_NAME and the "
                "database name on the server."
            )
        if any(
            term in lower_message
            for term in ("ssl", "tls", "certificate", "hostname mismatch")
        ):
            return (
                "The secure database connection failed its SSL/TLS check. Verify "
                "the TiDB Cloud host and CA certificate; certificate verification "
                "remains enabled."
            )
        if (
            getattr(exc, "errno", None) == 1064
            or "tidb_enable_noop_functions" in lower_message
            or any(
                term in lower_message
                for term in (
                    "not supported",
                    "does not support",
                    "doesn't support",
                    "unsupported",
                    "compatibility",
                )
            )
        ):
            return (
                "SQL compatibility error. Check that the SQL syntax and functions "
                "are supported by TiDB/MySQL."
            )

    return _redact_sensitive_error_details(message)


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
