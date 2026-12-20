import os
import unittest
from unittest.mock import patch

from config import get_config_value


class ConfigTests(unittest.TestCase):
    def test_environment_value_takes_precedence_over_streamlit_secret(self) -> None:
        with patch.dict(os.environ, {"QUERYMATE_TEST_SETTING": "from environment"}):
            with patch(
                "config._read_streamlit_secret", return_value="from secrets"
            ):
                value = get_config_value("QUERYMATE_TEST_SETTING")

        self.assertEqual(value, "from environment")

    def test_reads_streamlit_secret_when_environment_value_is_missing(self) -> None:
        with patch.dict(os.environ, {"QUERYMATE_TEST_SETTING": ""}):
            with patch(
                "config._read_streamlit_secret", return_value="from secrets"
            ):
                value = get_config_value("QUERYMATE_TEST_SETTING")

        self.assertEqual(value, "from secrets")

    def test_uses_default_when_environment_and_secret_are_missing(self) -> None:
        with patch.dict(os.environ, {"QUERYMATE_TEST_SETTING": ""}):
            with patch("config._read_streamlit_secret", return_value=None):
                value = get_config_value("QUERYMATE_TEST_SETTING", "default")

        self.assertEqual(value, "default")

    def test_missing_groq_key_has_a_clear_configuration_error(self) -> None:
        from llm import _client

        with patch("llm.get_config_value", return_value=""):
            with self.assertRaisesRegex(ValueError, "GROQ_API_KEY"):
                _client()


if __name__ == "__main__":
    unittest.main()
