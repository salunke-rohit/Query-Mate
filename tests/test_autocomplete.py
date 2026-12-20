import json
import tempfile
import unittest
from pathlib import Path

from autocomplete import (
    _cosine_similarity,
    get_suggestions,
    load_history,
    record_query,
)


class AutocompleteTests(unittest.TestCase):
    def test_prefix_match_ranks_first_without_network_access(self) -> None:
        suggestions = get_suggestions("show monthly", limit=3)

        self.assertEqual(
            suggestions[0], "show monthly revenue trend for this year"
        )

    def test_history_is_persisted_and_used_as_suggestion(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            record_query("show recent invoices", "SELECT 1", path)

            suggestions = get_suggestions(
                "show recent", history_path=path, limit=1
            )
            saved = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(suggestions, ["show recent invoices"])
        self.assertEqual(saved[0]["sql"], "SELECT 1")

    def test_saving_same_question_updates_its_existing_history_entry(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            path.write_text(
                json.dumps(
                    [
                        {"question": "show recent invoices", "sql": "SELECT 1"},
                        {"question": "show customers", "sql": "SELECT 2"},
                    ]
                ),
                encoding="utf-8",
            )

            record_query("show recent invoices", "SELECT 3", path)
            saved_history = load_history(path)

        self.assertEqual(
            saved_history,
            [
                {"question": "show recent invoices", "sql": "SELECT 3"},
                {"question": "show customers", "sql": "SELECT 2"},
            ],
        )

    def test_cosine_similarity_for_identical_text_is_one(self) -> None:
        similarity = _cosine_similarity(
            "orders by status",
            "orders by status",
            ["orders by status", "customers by region"],
        )

        self.assertAlmostEqual(similarity, 1.0)


if __name__ == "__main__":
    unittest.main()
