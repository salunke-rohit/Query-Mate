import unittest

from db import SQLGuardError, get_schema, run_query, validate_read_only_sql


class FakeCursor:
    def __init__(self, connection: "FakeConnection") -> None:
        self.connection = connection
        self.query = ""
        self.column_names = ["id"]

    def execute(self, query: str, params: tuple[str, ...] | None = None) -> None:
        self.query = query
        self.connection.in_transaction = True

    def fetchall(self) -> list[dict[str, object]]:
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

    def cursor(self, dictionary: bool = False) -> FakeCursor:
        return FakeCursor(self)

    def start_transaction(self, readonly: bool = False) -> None:
        if self.in_transaction:
            raise RuntimeError("Transaction already in progress")
        self.readonly_transactions.append(readonly)
        self.in_transaction = True

    def rollback(self) -> None:
        self.in_transaction = False


class SQLGuardTests(unittest.TestCase):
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
