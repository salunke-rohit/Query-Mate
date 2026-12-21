import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import mysql.connector

from db import (
    TIDB_NOOP_SETTING,
    SQLGuardError,
    connect_to_mysql,
    database_error_message,
    discover_databases,
    get_schema,
    is_tidb_cloud_host,
    run_query,
    validate_read_only_sql,
)


class FakeCursor:
    def __init__(self, connection: "FakeConnection") -> None:
        self.connection = connection
        self.query = ""
        self.column_names = ["id"]

    def execute(self, query: str, params: tuple[str, ...] | None = None) -> None:
        self.query = query
        self.connection.queries.append(query)
        self.connection.in_transaction = True

    def fetchall(self) -> list[Any]:
        if "SHOW DATABASES" in self.query:
            return [("ecommerce",)]
        if "INFORMATION_SCHEMA.TABLES" in self.query:
            return [{"table_name": "users", "approximate_rows": 1}]
        if "INFORMATION_SCHEMA.COLUMNS" in self.query:
            return [{"table_name": "users", "column_name": "id", "column_type": "int"}]
        return [{"id": 1}]

    def close(self) -> None:
        pass


class FakeConnection:
    def __init__(self) -> None:
        self.in_transaction = False
        self.readonly_transactions = []
        self.queries = []
        self.closed = False

    def cursor(self, dictionary: bool = False) -> FakeCursor:
        return FakeCursor(self)

    def start_transaction(self, readonly: bool = False) -> None:
        if self.in_transaction:
            raise RuntimeError("Transaction already in progress")
        self.readonly_transactions.append(readonly)
        self.in_transaction = True

    def rollback(self) -> None:
        self.in_transaction = False

    def close(self) -> None:
        self.closed = True


class SQLGuardTests(unittest.TestCase):
    def test_local_mysql_connection_does_not_apply_tidb_options(self) -> None:
        connection = FakeConnection()

        with patch(
            "db.mysql.connector.connect", return_value=connection
        ) as connect:
            result = connect_to_mysql(
                "localhost", 3306, "local_user", "local_password", "ecommerce"
            )

        self.assertIs(result, connection)
        self.assertNotIn("ssl_verify_cert", connect.call_args.kwargs)
        self.assertNotIn("tls_versions", connect.call_args.kwargs)
        self.assertEqual(connection.queries, [])

    def test_tidb_connection_enables_tls_and_noop_setting(self) -> None:
        connection = FakeConnection()

        with patch(
            "db.mysql.connector.connect", return_value=connection
        ) as connect:
            result = connect_to_mysql(
                "gateway.example.tidbcloud.com",
                4000,
                "tidb_user",
                "tidb_password",
                "ecommerce",
            )

        self.assertIs(result, connection)
        self.assertFalse(connect.call_args.kwargs["ssl_disabled"])
        self.assertTrue(connect.call_args.kwargs["ssl_verify_cert"])
        self.assertTrue(connect.call_args.kwargs["ssl_verify_identity"])
        self.assertEqual(
            connect.call_args.kwargs["tls_versions"], ["TLSv1.2", "TLSv1.3"]
        )
        self.assertEqual(connection.queries, [TIDB_NOOP_SETTING])

    def test_tidb_pem_ca_is_used_and_removed_after_connecting(self) -> None:
        connection = FakeConnection()
        certificate = (
            "-----BEGIN CERTIFICATE-----\nplaceholder\n"
            "-----END CERTIFICATE-----"
        )
        temporary_paths = []

        def connect_with_ca(**options: Any) -> FakeConnection:
            ca_path = Path(options["ssl_ca"])
            self.assertEqual(ca_path.read_text(encoding="utf-8"), certificate)
            temporary_paths.append(ca_path)
            return connection

        with patch("db.mysql.connector.connect", side_effect=connect_with_ca):
            connect_to_mysql(
                "gateway.example.tidbcloud.com",
                4000,
                "tidb_user",
                "tidb_password",
                ssl_ca=certificate,
            )

        self.assertFalse(temporary_paths[0].exists())

    def test_tidb_detection_does_not_match_unrelated_hosts(self) -> None:
        self.assertTrue(is_tidb_cloud_host("GATEWAY.TIDBCLOUD.COM."))
        self.assertFalse(is_tidb_cloud_host("tidbcloud.com.example.net"))
        self.assertFalse(is_tidb_cloud_host("localhost"))

    def test_database_discovery_uses_the_connected_database_session(self) -> None:
        connection = FakeConnection()

        databases = discover_databases(connection)

        self.assertEqual(databases, ["ecommerce"])
        self.assertEqual(connection.queries, ["SHOW DATABASES"])

    def test_tidb_session_setup_failure_closes_the_connection(self) -> None:
        connection = FakeConnection()

        def fail_session_setting(
            cursor: FakeCursor,
            query: str,
            params: tuple[str, ...] | None = None,
        ) -> None:
            raise mysql.connector.Error(msg="unknown TiDB system variable")

        with patch("db.mysql.connector.connect", return_value=connection):
            with patch.object(FakeCursor, "execute", fail_session_setting):
                with self.assertRaises(mysql.connector.Error):
                    connect_to_mysql(
                        "gateway.example.tidbcloud.com",
                        4000,
                        "tidb_user",
                        "tidb_password",
                    )

        self.assertTrue(connection.closed)

    def test_database_errors_are_clear_without_exposing_credentials(self) -> None:
        credentials_error = mysql.connector.Error(
            msg="Access denied for user", errno=1045
        )
        missing_database_error = mysql.connector.Error(
            msg="Unknown database", errno=1049
        )
        ssl_error = mysql.connector.Error(msg="SSL certificate verify failed")
        compatibility_error = mysql.connector.Error(
            msg="Unknown variable tidb_enable_noop_functions"
        )

        self.assertEqual(
            database_error_message(credentials_error),
            "Database credentials were rejected. Verify DB_USER and DB_PASSWORD.",
        )
        self.assertIn(
            "database was not found",
            database_error_message(missing_database_error).lower(),
        )
        self.assertIn("SSL/TLS", database_error_message(ssl_error))
        self.assertIn(
            "SQL compatibility error",
            database_error_message(compatibility_error),
        )

    def test_database_error_message_handles_normal_and_empty_exceptions(
        self,
    ) -> None:
        self.assertEqual(
            database_error_message(RuntimeError("Database is unavailable.")),
            "Database is unavailable.",
        )
        self.assertEqual(
            database_error_message(RuntimeError("")),
            "RuntimeError",
        )

    def test_database_error_message_redacts_credentials_and_connection_strings(
        self,
    ) -> None:
        error = RuntimeError(
            "mysql://reader:password@db.example/ecommerce "
            "DB_PASSWORD=secret-value"
        )

        message = database_error_message(error)

        self.assertNotIn("reader:password", message)
        self.assertNotIn("secret-value", message)
        self.assertIn("[redacted database connection string]", message)
        self.assertIn("DB_PASSWORD=[redacted]", message)

    def test_schema_discovery_cleans_transaction_before_query(self) -> None:
        connection = FakeConnection()

        schema = get_schema(connection, "test_db")
        rows, columns, _ = run_query(connection, "SELECT id FROM users")

        self.assertEqual(schema[0]["name"], "users")
        self.assertEqual(rows, [{"id": 1}])
        self.assertEqual(columns, ["id"])
        self.assertEqual(connection.readonly_transactions, [True])
        self.assertFalse(connection.in_transaction)

    def test_adds_limit_to_select_and_with_queries(self) -> None:
        self.assertIn("LIMIT 100", validate_read_only_sql("SELECT id FROM users"))
        with_query = validate_read_only_sql(
            "WITH recent AS (SELECT id FROM users) SELECT id FROM recent; -- existing query"
        )
        self.assertIn("LIMIT 100", with_query)
        self.assertTrue(with_query.endswith(";"))

    def test_preserves_existing_limit(self) -> None:
        sql = "SELECT id FROM users LIMIT 5"

        self.assertEqual(validate_read_only_sql(sql), sql)

    def test_rejects_mutations_and_multiple_statements(self) -> None:
        for sql in (
            "DELETE FROM users",
            "SELECT id FROM users; DROP TABLE users",
            "SELECT GET_LOCK('x', 1)",
            "SELECT @value := 1",
            "SELECT id FROM users INTO OUTFILE 'dump.txt'",
        ):
            with self.subTest(sql=sql), self.assertRaises(SQLGuardError):
                validate_read_only_sql(sql)

    def test_rejects_locking_reads_and_other_blocked_functions(self) -> None:
        for sql in (
            "SELECT id FROM users FOR UPDATE",
            "SELECT SLEEP(1)",
            "SELECT RELEASE_LOCK('querymate-lock')",
        ):
            with self.subTest(sql=sql), self.assertRaises(SQLGuardError):
                validate_read_only_sql(sql)


if __name__ == "__main__":
    unittest.main()
