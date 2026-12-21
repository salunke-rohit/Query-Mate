import importlib
import os
import unittest
from unittest.mock import patch

from streamlit.errors import StreamlitSecretNotFoundError

from config import _read_streamlit_secret, get_config_value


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

    def test_missing_secret_config_key_is_ignored(self) -> None:
        class MissingSecrets:
            @property
            def secrets(self) -> object:
                raise KeyError("config")

        with patch("config.st", MissingSecrets()):
            self.assertIsNone(_read_streamlit_secret("GROQ_API_KEY"))

    def test_missing_streamlit_secrets_file_is_ignored(self) -> None:
        class MissingSecrets:
            @property
            def secrets(self) -> object:
                raise StreamlitSecretNotFoundError("No secrets configured.")

        with patch("config.st", MissingSecrets()):
            self.assertIsNone(_read_streamlit_secret("GROQ_API_KEY"))

    def test_non_secret_settings_have_safe_defaults(self) -> None:
        setting_names = (
            "DB_HOST",
            "DB_PORT",
            "DB_NAME",
            "GROQ_MODEL",
            "GROQ_API_KEY",
        )
        with patch.dict(os.environ, {name: "" for name in setting_names}):
            with patch("config._read_streamlit_secret", return_value=None):
                self.assertEqual(get_config_value("DB_HOST"), "localhost")
                self.assertEqual(get_config_value("DB_PORT"), "3306")
                self.assertEqual(get_config_value("DB_NAME"), "ecommerce")
                self.assertEqual(
                    get_config_value("GROQ_MODEL"), "llama-3.3-70b-versatile"
                )
                self.assertEqual(get_config_value("GROQ_API_KEY"), "")

    def test_llm_import_does_not_read_streamlit_secrets(self) -> None:
        import llm

        with patch("config.get_config_value") as get_config_value:
            importlib.reload(llm)
            get_config_value.assert_not_called()

        importlib.reload(llm)

    def test_missing_groq_key_has_a_clear_configuration_error(self) -> None:
        from llm import _client

        with patch("llm.get_config_value", return_value=""):
            with self.assertRaisesRegex(ValueError, "GROQ_API_KEY"):
                _client()


if __name__ == "__main__":
    unittest.main()
