"""Read application settings from local environment variables or Streamlit secrets."""

from __future__ import annotations

import os

import streamlit as st
from dotenv import load_dotenv
from streamlit.errors import StreamlitSecretNotFoundError


load_dotenv()

DEFAULT_CONFIG_VALUES = {
    "DB_HOST": "localhost",
    "DB_PORT": "3306",
    "DB_NAME": "ecommerce",
    "GROQ_MODEL": "llama-3.3-70b-versatile",
}


def _read_streamlit_secret(name: str) -> object | None:
    """Return one Streamlit secret when a secrets file is available."""
    try:
        return st.secrets.get(name)
    except (StreamlitSecretNotFoundError, KeyError):
        return None


def get_config_value(name: str, default: str = "") -> str:
    """Read environment, Streamlit secrets, or a safe application default."""
    environment_value = os.getenv(name)
    if environment_value:
        return environment_value

    secret_value = _read_streamlit_secret(name)
    if secret_value is not None:
        return str(secret_value)
    if default:
        return default
    return DEFAULT_CONFIG_VALUES.get(name, default)
