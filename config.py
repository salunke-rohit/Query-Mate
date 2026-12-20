"""Read application settings from local environment variables or Streamlit secrets."""

from __future__ import annotations

import os

import streamlit as st
from dotenv import load_dotenv
from streamlit.errors import StreamlitSecretNotFoundError


load_dotenv()


def _read_streamlit_secret(name: str) -> object | None:
    """Return one Streamlit secret when a secrets file is available."""
    try:
        return st.secrets.get(name)
    except StreamlitSecretNotFoundError:
        return None


def get_config_value(name: str, default: str = "") -> str:
    """Prefer a non-empty environment value, then Streamlit secrets."""
    environment_value = os.getenv(name)
    if environment_value:
        return environment_value

    secret_value = _read_streamlit_secret(name)
    if secret_value is None:
        return default
    return str(secret_value)
