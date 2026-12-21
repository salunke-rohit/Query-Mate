<<<<<<< HEAD
# QueryMate: Text-to-SQL Copilot
=======
<<<<<<< HEAD
# QueryMate: Local Text-to-SQL
=======
# QueryMate: Text-to-SQL Copilot
>>>>>>> 2f74717 (Add TiDB Cloud database support)
>>>>>>> 7744ca4 (pushind new db changes)

QueryMate is a Streamlit app for asking questions about a MySQL-compatible
database in plain English. It discovers databases and schema metadata, offers
offline query suggestions, and uses Groq only when you explicitly generate,
explain, or repair SQL. It supports local MySQL and TiDB Cloud.

## Requirements

- Python 3.10 or newer
- A local MySQL server or a TiDB Cloud instance and a database account
- A Groq API key for AI actions (schema browsing and autocomplete work without
  one)

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Replace the placeholder values in `.env` with your own settings. For local
MySQL, use `DB_HOST=localhost`, `DB_PORT=3306`, your local username and
password, and `DB_NAME=ecommerce`. You can also enter or change the connection
settings in the sidebar. `.env` is ignored by Git.

The app reads environment variables first and then Streamlit Secrets. On
Streamlit Community Cloud, add your TiDB Cloud credentials as top-level entries
in **App settings → Secrets**:

```toml
GROQ_API_KEY = "your_groq_api_key"
DB_HOST = "your_tidb_hostname"
DB_PORT = 4000
DB_USER = "your_tidb_username"
DB_PASSWORD = "your_tidb_password"
DB_NAME = "ecommerce"
# Optional for Dedicated: DB_SSL_CA = """<paste downloaded CA PEM here>"""
```

For TiDB Cloud Dedicated endpoints that need a downloaded CA certificate, you
can also provide `DB_SSL_CA` as the PEM certificate text in Streamlit Secrets
or as a path to the certificate file in `.env`. TiDB Cloud connections always
verify the server certificate and hostname and allow TLS 1.2/1.3; SSL is never
disabled. TiDB Cloud's standard Starter/Essential certificates use publicly
trusted roots, so a custom CA is usually unnecessary.

The sidebar Groq key stays in Streamlit session state and is not written to
disk. Never commit `.env` or `.streamlit/secrets.toml`.

Start the app:

```powershell
streamlit run app.py
```

In the sidebar, discover databases, choose one, and connect. Use Query Studio
to generate SQL, review and edit it, and then run it. TiDB Cloud sessions
enable `tidb_enable_noop_functions` on each new connection before schema or
query operations. `history.json` is created locally after a successful query
and is ignored by Git.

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

## Test locally

After setting `.env` to valid local MySQL credentials and starting MySQL:

```powershell
.\.venv\Scripts\Activate.ps1
python -m unittest discover -s tests -v
streamlit run app.py
```

In the app, click **Discover databases**, select `ecommerce`, and connect. Check
that the sidebar's schema explorer and **Database Schema** tab list its tables
and columns. Run `SELECT 1` from Query Studio to verify execution and result
display. To verify natural-language generation, set a valid `GROQ_API_KEY`,
enter a question, and click **Generate SQL Query**.

For TiDB Cloud, configure the secrets above and use the same discovery, schema,
and `SELECT 1` checks after deployment. The unit tests mock database
connections; they do not prove connectivity to a live local MySQL or TiDB Cloud
instance.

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

Project is done
