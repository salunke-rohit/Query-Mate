# QueryMate: Local Text-to-SQL Copilot

QueryMate is a small Streamlit app for asking questions about a local MySQL
database in plain English. It discovers databases and schema metadata, offers
offline query suggestions, and uses Groq only when you explicitly generate,
explain, or repair SQL.

## Requirements

- Python 3.10 or newer
- A local MySQL server and a database account
- A Groq API key for AI actions (schema browsing and autocomplete work without
  one)

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Replace the placeholder values in `.env` with your own settings. Set
`GROQ_API_KEY`, `DB_HOST`, `DB_USER`, and `DB_PASSWORD`.
`DB_PORT` defaults to `3306`, and `DB_HOST` defaults to `localhost` for local
development. `DB_NAME` is optional; when set, it is selected after database
discovery. You can also enter or change the MySQL settings in the sidebar.

The app reads environment variables first and then Streamlit secrets. On
Streamlit Community Cloud, add the same names as top-level entries in
**App settings → Secrets**:

```toml
GROQ_API_KEY = "your_groq_api_key"
DB_HOST = "your_mysql_host"
DB_PORT = 3306
DB_USER = "your_mysql_username"
DB_PASSWORD = "your_mysql_password"
DB_NAME = "your_database_name"
```

The sidebar Groq key stays in Streamlit session state and is not written to
disk. Never commit `.env` or `.streamlit/secrets.toml`.

Start the app:

```powershell
streamlit run app.py
```

In the sidebar, enter the MySQL host, port, user, and password. Discover
databases, choose one, and connect. Use Query Studio to generate SQL, review
and edit it, and then run it. `history.json` is created locally after a
successful query and is ignored by Git.

## Read-only safety

- Queries must parse as one `SELECT` or `WITH` statement.
- Write/DDL operations, SQL variables, locking reads, and selected
  side-effecting MySQL functions are rejected.
- `LIMIT 100` is added if the outer query has no limit.
- Execution uses a MySQL read-only transaction.

For defense in depth, configure MySQL with a dedicated account that has only
`SELECT` privileges on the intended database. SQL checks are not a replacement
for least-privilege database permissions.

## How it fits together

- `app.py` owns the Streamlit screens, session state, and button actions.
- `db.py` connects to MySQL, discovers schema, checks SQL, and runs queries.
- `llm.py` wraps Groq's official Python SDK. It makes no calls while typing.
- `autocomplete.py` ranks local templates and history with prefix matching
  and a small TF-IDF cosine-similarity implementation.
- `.env.example` documents optional environment configuration;
  `history.json` is local runtime data.

## Container

Build and run the image from this folder:

```powershell
docker build -t querymate .
docker run --rm -p 8501:8501 `
  --env GROQ_API_KEY=your-key `
  --env DB_HOST=your-mysql-host `
  --env DB_PORT=3306 `
  --env DB_USER=your-mysql-user `
  --env DB_PASSWORD=your-mysql-password `
  --env DB_NAME=your-database querymate
```

The app must be able to reach MySQL from inside the container. `localhost`
inside the container points to the container itself; use the appropriate host
address for your environment. For production, keep keys in a secret manager
and provide a least-privilege MySQL account.

## Interview quick answers

**How does autocomplete stay fast?** It ranks a small local corpus on each
input change. It uses prefix matching and TF-IDF cosine similarity, with no
network or LLM request.

**How is SQL generation constrained?** The prompt contains discovered schema,
then `db.py` parses the result and permits a single read-only query. Generated
SQL remains editable and is checked again before execution.

**Where are secrets stored?** The app reads values from environment variables
or Streamlit secrets. Locally, `python-dotenv` loads `.env`. A key entered in
the UI stays in Streamlit session state; `.env` is ignored by Git.

**What protects the database?** A SQL parser guard, a MySQL read-only
transaction, and a recommended MySQL account with only `SELECT` privileges.
