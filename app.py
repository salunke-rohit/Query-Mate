"""Streamlit interface for the local QueryMate SQL copilot."""

from __future__ import annotations

from typing import Any

import mysql.connector
import pandas as pd
import streamlit as st
from groq import APIError

from autocomplete import get_suggestions, load_history, record_query
from config import get_config_value
from db import (
    SQLGuardError,
    connect_to_mysql,
    database_error_message,
    discover_databases,
    get_schema,
    run_query,
)
from llm import explain_sql, fix_sql, generate_sql


SUGGESTION_CHIPS = [
    "show top 10 performing products",
    "monthly revenue trend",
    "orders by status",
    "count of daily deliveries",
]


def set_question(question: str) -> None:
    """Put a clicked suggestion into the prompt box."""
    st.session_state["question"] = question


def clear_sql() -> None:
    """Clear the SQL editor before the next page render."""
    st.session_state["sql_editor"] = ""
    st.session_state["explanation"] = ""
    st.session_state["query_error"] = ""
    st.session_state["query_result"] = None


def clear_ai_key() -> None:
    """Remove the UI-entered key from this Streamlit session."""
    st.session_state["groq_api_key"] = ""
    st.session_state["groq_key_input"] = ""


def toggle_error_details() -> None:
    """Toggle the expanded database error details."""
    st.session_state["error_details_open"] = not st.session_state.get(
        "error_details_open", False
    )


def load_history_entry(question: str, sql: str) -> None:
    """Load a past prompt and SQL before the editor is rendered again."""
    st.session_state["question"] = question
    st.session_state["sql_editor"] = sql


def fix_current_sql() -> None:
    """Ask the AI provider to repair the current SQL."""
    try:
        api_key = st.session_state.get("groq_api_key", "")
        if not api_key:
            raise ValueError(
                "Set GROQ_API_KEY in .env or Streamlit Cloud Secrets, "
                "or enter your key in the sidebar."
            )
        st.session_state["sql_editor"] = fix_sql(
            st.session_state.get("sql_editor", ""),
            st.session_state.get("query_error", ""),
            st.session_state.get("schema_cache", []),
            api_key,
        )
        st.session_state["query_error"] = ""
        st.session_state["fix_message"] = "Review the repaired SQL, then run it."
        st.session_state["fix_error"] = ""
    except APIError:
        st.session_state["fix_message"] = ""
        st.session_state["fix_error"] = (
            "The Groq request failed. Check the API key and try again."
        )
    except (ValueError, RuntimeError) as error:
        st.session_state["fix_message"] = ""
        st.session_state["fix_error"] = str(error)


def get_connection() -> Any | None:
    """Return the active MySQL connection if it is still open."""
    connection = st.session_state.get("mysql_connection")
    if connection is not None and not connection.is_connected():
        st.session_state["mysql_connection"] = None
        return None
    return connection


def show_schema_explorer(schema: list[dict[str, Any]]) -> None:
    """Render tables and their columns in the sidebar."""
    with st.sidebar.expander("Schema Explorer", expanded=True):
        if not schema:
            st.caption("Connect to a database to explore its schema.")
            return
        for table in schema:
            label = f"{table['name']} · {table['approx_rows']:,} approx. rows"
            with st.expander(label):
                for column in table["columns"]:
                    st.caption(f"{column['name']} · {column['type']}")


def initialize_session_state() -> None:
    """Set defaults for values that must survive Streamlit reruns."""
    st.session_state.setdefault("database_names", [])
    st.session_state.setdefault("schema_cache", [])
    st.session_state.setdefault("query_result", None)
    st.session_state.setdefault("query_error", "")
    st.session_state.setdefault("explanation", "")
    st.session_state.setdefault("groq_api_key", get_config_value("GROQ_API_KEY"))
    st.session_state.setdefault("fix_message", "")
    st.session_state.setdefault("fix_error", "")
    st.session_state.setdefault("error_details_open", False)


def render_header(connection: Any | None) -> None:
    """Show the app title and current database connection status."""
    header_left, header_right = st.columns([4, 2])
    with header_left:
        st.markdown("## QueryMate")
    with header_right:
        if connection is not None:
            database = st.session_state.get("selected_database", "MySQL")
            st.markdown(
                f'<div style="text-align:right;padding-top:1rem">'
                f'<span class="qm-connected">● Connected</span> · {database}</div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div style="text-align:right;padding-top:1rem;color:#667085">'
                "○ Disconnected</div>",
                unsafe_allow_html=True,
            )


def render_query_studio(
    connection: Any | None, schema: list[dict[str, Any]]
) -> None:
    """Render the question prompt, SQL editor, and query results."""
    if connection is not None:
        database = st.session_state.get(
            "selected_database", "MySQL-compatible database"
        )
        st.markdown(
            f'<div class="qm-banner">🛡️ Connected to MySQL-compatible database · '
            f'<b>{database}</b> · Read-only mode enforced</div>',
            unsafe_allow_html=True,
        )
    else:
        st.info("Connect to a MySQL or TiDB Cloud database from the sidebar.")

    st.subheader("Ask in Plain English")
    question = st.text_area(
        "Describe the data you need",
        placeholder="e.g. show top 10 performing products by revenue",
        height=86,
        label_visibility="collapsed",
        key="question",
    )

    if question.strip():
        suggestions = get_suggestions(question, schema)
    else:
        suggestions = SUGGESTION_CHIPS

    if suggestions:
        chip_columns = st.columns(min(4, len(suggestions)))
        for index, suggestion in enumerate(suggestions[:4]):
            with chip_columns[index]:
                st.button(
                    f"✨ {suggestion}",
                    key=f"suggestion_{index}",
                    on_click=set_question,
                    args=(suggestion,),
                    width="stretch",
                )

    if st.button("Generate SQL Query", type="primary"):
        try:
            api_key = st.session_state.get("groq_api_key", "")
            if not api_key:
                raise ValueError(
                    "Set GROQ_API_KEY in .env or Streamlit Cloud Secrets, "
                    "or enter your key in the sidebar."
                )
            if connection is None:
                raise ValueError("Connect to a MySQL database first.")
            st.session_state["sql_editor"] = generate_sql(
                question, schema, api_key
            )
            st.session_state["query_error"] = ""
        except APIError:
            st.error(
                "Could not generate SQL. Check the Groq API key and try again."
            )
        except (ValueError, RuntimeError) as error:
            st.error(f"Could not generate SQL: {error}")

    st.divider()
    st.subheader("Review & Edit SQL")
    sql_text = st.text_area(
        "SQL editor",
        height=200,
        label_visibility="collapsed",
        key="sql_editor",
        placeholder="Generated SQL will appear here. Review it before running.",
    )
    run_column, explain_column, clear_column = st.columns([1, 1, 1])
    with run_column:
        run_clicked = st.button(
            "▶ Run Query", type="primary", width="stretch"
        )
    with explain_column:
        explain_clicked = st.button("Explain SQL", width="stretch")
    with clear_column:
        st.button("× Clear", on_click=clear_sql, width="stretch")

    if run_clicked:
        try:
            if connection is None:
                raise ValueError("Connect to a MySQL database first.")
            rows, column_names, execution_time = run_query(connection, sql_text)
            st.session_state["query_result"] = {
                "rows": rows,
                "columns": column_names,
                "elapsed_ms": execution_time,
            }
            st.session_state["query_error"] = ""
            if question.strip():
                record_query(question, sql_text)
        except (SQLGuardError, ValueError) as error:
            st.session_state["query_error"] = str(error)
            st.session_state["query_result"] = None
        except mysql.connector.Error as error:
            st.session_state["query_error"] = database_error_message(
                error, operation="query"
            )
            st.session_state["query_result"] = None

    if explain_clicked:
        try:
            api_key = st.session_state.get("groq_api_key", "")
            if not api_key:
                raise ValueError(
                    "Set GROQ_API_KEY in .env or Streamlit Cloud Secrets, "
                    "or enter your key in the sidebar."
                )
            st.session_state["explanation"] = explain_sql(
                sql_text, schema, api_key
            )
        except APIError:
            st.session_state["explanation"] = (
                "Could not explain SQL. Check the Groq API key and try again."
            )
        except (ValueError, RuntimeError) as error:
            st.session_state["explanation"] = f"Could not explain SQL: {error}"

    explanation = st.session_state.get("explanation", "")
    if explanation:
        with st.container(border=True):
            st.markdown("#### Query Explanation")
            st.info(explanation)

    error_message = st.session_state.get("query_error", "")
    if error_message:
        st.error(f"SQL Execution Error: {error_message}")
        fix_column, details_column, _ = st.columns([1, 1, 4])
        with fix_column:
            st.button(
                "✨ Fix with AI",
                on_click=fix_current_sql,
                type="primary",
            )
        with details_column:
            st.button(
                "View Details",
                key="show_error_details",
                on_click=toggle_error_details,
            )
        if st.session_state.get("fix_message"):
            st.success(st.session_state["fix_message"])
        if st.session_state.get("fix_error"):
            st.warning(st.session_state["fix_error"])
        if st.session_state.get("error_details_open"):
            st.code(error_message)
        st.markdown("#### Preview")
        st.caption("Results pending fix…")

    query_result = st.session_state.get("query_result")
    if query_result is not None:
        result_left, result_right = st.columns([4, 1])
        with result_left:
            st.subheader(
                f"Results ({len(query_result['rows'])} rows returned · "
                f"{query_result['elapsed_ms']:.0f} ms)"
            )
        with result_right:
            data_frame = pd.DataFrame(
                query_result["rows"], columns=query_result["columns"]
            )
            st.download_button(
                "Download CSV",
                data=data_frame.to_csv(index=False).encode("utf-8"),
                file_name="querymate-results.csv",
                mime="text/csv",
                width="stretch",
            )
        st.dataframe(
            data_frame,
            width="stretch",
            hide_index=True,
        )


def render_schema_tab(schema: list[dict[str, Any]]) -> None:
    """Show the discovered tables and their columns."""
    st.subheader("Database Schema")
    if not schema:
        st.caption("Connect to a database to view its schema.")
    for table in schema:
        with st.expander(
            f"{table['name']} · {table['approx_rows']:,} approximate rows"
        ):
            st.dataframe(
                pd.DataFrame(table["columns"]),
                width="stretch",
                hide_index=True,
            )


def render_history_tab() -> None:
    """Show saved questions and let the user reload one into the editor."""
    st.subheader("Recent Queries")
    history = load_history()
    if not history:
        st.caption("Your saved query history will appear here.")
    for index, entry in enumerate(history):
        with st.expander(entry["question"]):
            st.code(entry["sql"], language="sql")
            st.button(
                "Load into editor",
                key=f"history_{index}",
                on_click=load_history_entry,
                args=(entry["question"], entry["sql"]),
            )


def main() -> None:
    st.set_page_config(
        page_title="QueryMate · Text-to-SQL Copilot",
        page_icon="🧭",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(
        """
        <style>
        .stApp { background: #f8fafc; color: #172033; }
        section[data-testid="stSidebar"] {
            background: #ffffff; border-right: 1px solid #e5e9f0;
        }
        .qm-brand { font-size: 1.35rem; font-weight: 700; color: #15213a; }
        .qm-subtitle { color: #667085; font-size: .82rem; margin-top: -.25rem; }
        .qm-banner {
            border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px 16px;
            background: #fff; margin: 0 0 1.1rem 0; color: #344054;
        }
        .qm-connected { color: #16834a; font-weight: 600; }
        div.stButton > button { border-radius: 8px; font-weight: 500; }
        div.stButton > button[kind="primary"] {
            background: #2957d9; border-color: #2957d9;
        }
        div[data-testid="stDataFrame"] { border: 1px solid #e2e8f0; border-radius: 8px; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    initialize_session_state()

    connection = get_connection()
    schema = st.session_state["schema_cache"]

    with st.sidebar:
        st.markdown('<div class="qm-brand">🧭 QueryMate</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="qm-subtitle">Text-to-SQL Copilot</div>',
            unsafe_allow_html=True,
        )
        st.divider()
        st.subheader("Database Connection")
        host_default = get_config_value("DB_HOST", "localhost")
        port_setting = get_config_value("DB_PORT", "3306")
        user_default = get_config_value("DB_USER")
        password_default = get_config_value("DB_PASSWORD")
        database_name_default = get_config_value("DB_NAME")

        try:
            port_default = int(port_setting)
        except ValueError:
            port_default = 3306
            st.error("DB_PORT must be a whole number between 1 and 65535.")

        if port_default < 1 or port_default > 65535:
            port_default = 3306
            st.error("DB_PORT must be a whole number between 1 and 65535.")

        with st.form("mysql_connection_form"):
            host = st.text_input("Host", value=host_default)
            port = st.number_input(
                "Port", min_value=1, max_value=65535, value=port_default
            )
            user = st.text_input("User", value=user_default)
            password = st.text_input(
                "Password", value=password_default, type="password"
            )
            discover_clicked = st.form_submit_button("Discover databases")
        if discover_clicked:
            if not user.strip():
                st.error(
                    "Enter a database user or set DB_USER in .env or "
                    "Streamlit Cloud Secrets."
                )
            else:
                try:
                    temporary_connection = connect_to_mysql(
                        host,
                        int(port),
                        user,
                        password,
                        ssl_ca=get_config_value("DB_SSL_CA") or None,
                    )
                    try:
                        st.session_state["database_names"] = discover_databases(
                            temporary_connection
                        )
                    finally:
                        temporary_connection.close()
                    st.session_state["mysql_config"] = {
                        "host": host,
                        "port": int(port),
                        "user": user,
                        "password": password,
                    }
                    st.success("Database server reached.")
                    if not st.session_state["database_names"]:
                        st.warning(
                            "No databases are visible to this account. Check "
                            "DB_NAME and the account's database permissions."
                        )
                except mysql.connector.Error as error:
                    st.error(database_error_message(error))

        config = st.session_state.get("mysql_config", {})
        database_names = st.session_state["database_names"]
        if database_names:
            selected_database_index = 0
            if database_name_default in database_names:
                selected_database_index = database_names.index(
                    database_name_default
                )
            elif database_name_default:
                st.error(
                    f"Configured database '{database_name_default}' was not "
                    "found. Check DB_NAME or choose an available database."
                )
            selected_database = st.selectbox(
                "Database", database_names, index=selected_database_index
            )
            if st.button(
                "Connect to database", type="primary", width="stretch"
            ):
                active_connection = None
                try:
                    old_connection = get_connection()
                    if old_connection is not None:
                        old_connection.close()
                    active_connection = connect_to_mysql(
                        config["host"],
                        config["port"],
                        config["user"],
                        config["password"],
                        selected_database,
                        ssl_ca=get_config_value("DB_SSL_CA") or None,
                    )
                    new_schema = get_schema(active_connection, selected_database)
                    st.session_state["mysql_connection"] = active_connection
                    st.session_state["selected_database"] = selected_database
                    st.session_state["schema_cache"] = new_schema
                    schema = new_schema
                    connection = active_connection
                    st.success(f"Connected to {selected_database}.")
                except mysql.connector.Error as error:
                    if active_connection is not None:
                        active_connection.close()
                    st.session_state["mysql_connection"] = None
                    st.error(
                        database_error_message(
                            error, operation="schema", database=selected_database
                        )
                    )

        if connection is not None:
            st.markdown(
                '<span class="qm-connected">● Connected</span>',
                unsafe_allow_html=True,
            )
        else:
            st.caption("Not connected")

        st.divider()
        provider_key = st.session_state.get("groq_api_key") or ""
        if not provider_key:
            st.session_state["groq_api_key"] = st.text_input(
                "Enter Groq API Key",
                type="password",
                help=(
                    "Used only for explicit Generate, Explain, and Fix actions. "
                    "You can also configure GROQ_API_KEY in .env or "
                    "Streamlit Cloud Secrets."
                ),
                key="groq_key_input",
            )
        else:
            configured_api_key = get_config_value("GROQ_API_KEY")
            if configured_api_key:
                st.caption("Groq AI key is available from environment or secrets.")
            else:
                st.caption("Groq AI key is available from this session.")
                st.button("Clear AI key", on_click=clear_ai_key)

        show_schema_explorer(schema)

    render_header(connection)

    studio_tab, schema_tab, history_tab = st.tabs(
        ["Query Studio", "Database Schema", "History"]
    )

    with studio_tab:
        render_query_studio(connection, schema)

    with schema_tab:
        render_schema_tab(schema)

    with history_tab:
        render_history_tab()


if __name__ == "__main__":
    main()
