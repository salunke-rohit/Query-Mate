"""Explicit-action Groq helpers for SQL generation, explanation, and repair."""

from __future__ import annotations

from typing import Any

from groq import Groq

from config import get_config_value


MODEL = get_config_value("GROQ_MODEL", "llama-3.3-70b-versatile")


def _client(api_key: str | None = None) -> Groq:
    """Build a Groq client from the session key, environment, or secrets."""
    key = api_key or get_config_value("GROQ_API_KEY")
    if not key:
        raise ValueError(
            "Set GROQ_API_KEY in .env or Streamlit Cloud Secrets, "
            "or enter a key in the app sidebar."
        )
    return Groq(api_key=key)


def _schema_text(schema: list[dict[str, Any]]) -> str:
    """Format discovered table and column names for an AI prompt."""
    if not schema:
        return "No schema metadata is available."
    lines = []
    for table in schema:
        columns = ", ".join(
            f"{column['name']} ({column['type']})"
            for column in table.get("columns", [])
        )
        lines.append(f"{table['name']}: {columns}")
    return "\n".join(lines)


def _complete(prompt: str, api_key: str | None = None) -> str:
    """Send one user-requested completion to Groq."""
    response = _client(api_key).chat.completions.create(
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are QueryMate, a MySQL assistant. Be concise and use only "
                    "the provided schema. Never suggest data changes or multiple "
                    "statements. SQL output must be a single SELECT or WITH query."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.1,
    )
    answer = response.choices[0].message.content
    if not answer:
        raise RuntimeError("The AI provider returned an empty response.")
    return answer.strip()


def _remove_fence(text: str) -> str:
    """Remove optional Markdown fences around SQL returned by the model."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return cleaned


def generate_sql(
    question: str, schema: list[dict[str, Any]], api_key: str | None = None
) -> str:
    """Generate one MySQL SELECT statement for a plain-English question."""
    result = _complete(
        "Write one MySQL query for this request. Return SQL only, without "
        "markdown fences. Do not invent tables or columns.\n\n"
        f"Schema:\n{_schema_text(schema)}\n\nRequest:\n{question}",
        api_key,
    )
    return _remove_fence(result)


def explain_sql(
    sql: str, schema: list[dict[str, Any]], api_key: str | None = None
) -> str:
    """Explain a SQL query in accessible language."""
    return _complete(
        "Explain this MySQL query in plain English. Mention its tables, "
        "filters, grouping, and row limit when present. Do not execute it.\n\n"
        f"Schema:\n{_schema_text(schema)}\n\nSQL:\n{sql}",
        api_key,
    )


def fix_sql(
    sql: str,
    error: str,
    schema: list[dict[str, Any]],
    api_key: str | None = None,
) -> str:
    """Suggest a corrected single SELECT query after a database error."""
    result = _complete(
        "Correct this MySQL query using the database error. Return only one "
        "SELECT or WITH query, without markdown fences. Do not add write "
        "operations or invent schema details.\n\n"
        f"Schema:\n{_schema_text(schema)}\n\n"
        f"SQL:\n{sql}\n\nDatabase error:\n{error}",
        api_key,
    )
    return _remove_fence(result)
