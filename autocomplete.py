"""Offline prompt suggestions using templates, local history, and TF-IDF."""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


HISTORY_PATH = Path(__file__).with_name("history.json")
DEFAULT_TEMPLATES = [
    "show top 10 performing products by revenue",
    "show monthly revenue trend for this year",
    "show total orders grouped by status",
    "show top 10 customers by order count",
    "count of daily deliveries",
]


def _tokens(text: str) -> list[str]:
    """Normalize text into simple searchable tokens."""
    return re.findall(r"[a-z0-9_]+", text.lower())


def load_history(path: Path = HISTORY_PATH) -> list[dict[str, str]]:
    """Load prior prompts without creating a history file prematurely."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as history_file:
        data = json.load(history_file)
    if not isinstance(data, list):
        raise ValueError("Query history must be a JSON list.")

    history_entries = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if "question" not in item or "sql" not in item:
            continue

        history_entry = {
            "question": str(item["question"]),
            "sql": str(item["sql"]),
        }
        history_entries.append(history_entry)

    return history_entries


def record_query(
    question: str, sql: str, path: Path = HISTORY_PATH
) -> None:
    """Save a successful prompt and its SQL in the local history file."""
    history = load_history(path)
    entry = {
        "question": question.strip(),
        "sql": sql.strip(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    updated_history = []
    for history_entry in history:
        if history_entry["question"] != entry["question"]:
            updated_history.append(history_entry)

    history = updated_history
    history.insert(0, entry)
    path.write_text(
        json.dumps(history[:100], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _schema_templates(schema: list[dict[str, Any]]) -> list[str]:
    """Create useful local prompt starters from known table names."""
    templates: list[str] = []
    for table in schema:
        name = str(table["name"]).lower()
        if "product" in name:
            templates.extend(
                [
                    "show top 10 performing products by revenue",
                    "show products with the highest price",
                ]
            )
        if "order" in name:
            templates.extend(
                [
                    "show total orders grouped by status",
                    "show monthly order trend",
                ]
            )
        if "customer" in name:
            templates.append("show top 10 customers by order count")
    return templates


def _count_tokens(text: str) -> dict[str, int]:
    """Count how many times each token appears in a piece of text."""
    token_counts: dict[str, int] = {}
    for token in _tokens(text):
        if token in token_counts:
            token_counts[token] += 1
        else:
            token_counts[token] = 1
    return token_counts


def _get_document_frequencies(documents: list[str]) -> dict[str, int]:
    """Count how many documents contain each token."""
    document_frequencies: dict[str, int] = {}
    for document in documents:
        unique_tokens = set(_tokens(document))
        for token in unique_tokens:
            if token in document_frequencies:
                document_frequencies[token] += 1
            else:
                document_frequencies[token] = 1

    return document_frequencies


def _weighted_vector(
    token_counts: dict[str, int],
    document_count: int,
    document_frequencies: dict[str, int],
) -> dict[str, float]:
    """Give each token a TF-IDF-style weight."""
    weighted_tokens: dict[str, float] = {}
    for token, count in token_counts.items():
        term_frequency_weight = 1 + math.log(count)
        document_frequency = document_frequencies.get(token, 0)
        inverse_document_frequency = math.log(
            1 + document_count / (1 + document_frequency)
        )
        weighted_tokens[token] = (
            term_frequency_weight * inverse_document_frequency
        )
    return weighted_tokens


def _cosine_similarity(left: str, right: str, documents: list[str]) -> float:
    """Compare two texts using TF-IDF-style weights and cosine similarity."""
    document_count = max(len(documents), 1)
    document_frequencies = _get_document_frequencies(documents)

    left_counts = _count_tokens(left)
    right_counts = _count_tokens(right)
    left_vector = _weighted_vector(
        left_counts, document_count, document_frequencies
    )
    right_vector = _weighted_vector(
        right_counts, document_count, document_frequencies
    )

    # Cosine similarity is the shared weight divided by both vector lengths.
    dot_product = 0.0
    shared_tokens = set(left_vector) & set(right_vector)
    for token in shared_tokens:
        dot_product += left_vector[token] * right_vector[token]

    left_squared_length = 0.0
    for weight in left_vector.values():
        left_squared_length += weight * weight

    right_squared_length = 0.0
    for weight in right_vector.values():
        right_squared_length += weight * weight

    left_length = math.sqrt(left_squared_length)
    right_length = math.sqrt(right_squared_length)
    if not left_length or not right_length:
        return 0.0
    return dot_product / (left_length * right_length)


def get_suggestions(
    text: str,
    schema: list[dict[str, Any]] | None = None,
    history_path: Path = HISTORY_PATH,
    limit: int = 4,
) -> list[str]:
    """Rank offline templates and past prompts for the current text."""
    if limit <= 0:
        return []

    history = load_history(history_path)
    prompts = []
    for history_entry in history:
        prompts.append(history_entry["question"])

    schema_templates = _schema_templates(schema or [])
    for template in schema_templates:
        prompts.append(template)
    for template in DEFAULT_TEMPLATES:
        prompts.append(template)

    unique_prompts = []
    seen_prompts = set()
    for prompt in prompts:
        if prompt not in seen_prompts:
            seen_prompts.add(prompt)
            unique_prompts.append(prompt)

    query = text.strip().lower()
    if not query:
        return unique_prompts[:limit]

    documents = [query] + unique_prompts
    scored_suggestions = []
    for prompt in unique_prompts:
        normalized_prompt = prompt.lower()
        prefix_boost = 1.0 if normalized_prompt.startswith(query) else 0.0
        similarity = _cosine_similarity(query, prompt, documents)
        total_score = prefix_boost + similarity
        sort_values = (total_score, prefix_boost, normalized_prompt)
        scored_suggestions.append((sort_values, prompt))

    scored_suggestions.sort(key=lambda suggestion: suggestion[0], reverse=True)

    ranked_suggestions = []
    for _, prompt in scored_suggestions[:limit]:
        ranked_suggestions.append(prompt)
    return ranked_suggestions
