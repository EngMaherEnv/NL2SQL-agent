# NL2SQL Agent

A natural language to SQL query agent for a car rental database. Ask questions in plain English and get accurate SQL queries, data tables, and natural language summaries — all powered by an AI agent pipeline built with **LangGraph**, **FastAPI**, and a modern web UI.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.109-green)
![LangGraph](https://img.shields.io/badge/LangGraph-Agentic-purple)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-blue)

---

## Table of Contents

- [Architecture Overview](#architecture-overview)
- [Features](#features)
  - [Multi-Node Agent Pipeline](#1-multi-node-agent-pipeline)
  - [Input Security Guard](#2-input-security-guard)
  - [Intelligent Question Rephraser](#3-intelligent-question-rephraser)
  - [Query Complexity Planner](#4-query-complexity-planner)
  - [SQL Generation with Schema Awareness](#5-sql-generation-with-schema-awareness)
  - [SQL Validation and Security](#6-sql-validation-and-security)
  - [Query Execution with Pagination](#7-query-execution-with-pagination)
  - [Multi-Step Query Aggregation](#8-multi-step-query-aggregation)
  - [Natural Language Response Generation](#9-natural-language-response-generation)
  - [Follow-Up Question Suggestions](#10-follow-up-question-suggestions)
  - [Conversational Memory](#11-conversational-memory)
  - [Private Column Filtering](#12-private-column-filtering)
  - [Dynamic Schema Introspection](#13-dynamic-schema-introspection)
  - [Multi-LLM Provider Support](#14-multi-llm-provider-support)
  - [Web UI with Pipeline Viewer](#15-web-ui-with-pipeline-viewer)
  - [Structured Logging](#16-structured-logging)
  - [Custom Error Handling](#17-custom-error-handling)
  - [Auto-Retry on Failure](#18-auto-retry-on-failure)
- [Database Schema](#database-schema)
- [Getting Started](#getting-started)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
  - [Running the Application](#running-the-application)
- [Project Structure](#project-structure)
- [API Reference](#api-reference)
- [Configuration](#configuration)

---

## Architecture Overview

The agent uses a **LangGraph state machine** with 8 connected nodes that process each user query through a defined pipeline:

```
User Question
     |
     v
[Input Guard] --blocked--> END
     |
     v (safe)
[Question Rephraser] -- resolves pronouns & context from chat history
     |
     v
[Query Planner] -- classifies SIMPLE vs COMPLEX, creates step plan
     |
     v
[Query Generator] -- converts plan step to SQL (schema-aware, plan-aware)
     |
     v
[Query Validator] -- security checks + EXPLAIN dry-run
     |  |
     |  v (invalid, retryable)
     |  [Query Generator] (retry up to 3x)
     v (valid)
[Query Executer] -- runs SQL with pagination
     |  |
     |  v (error, retryable)
     |  [Query Generator] (retry up to 3x)
     v
[Step Aggregator] -- saves intermediate results, routes to next step or response
     |  |
     |  v (more steps in plan)
     |  [Query Generator] (next step)
     v (all steps done)
[Response Generator] -- LLM summarizes results in natural language
     |
     v
END (response returned to user)
```

---

## Features

### 1. Multi-Node Agent Pipeline

The core of the application is an 8-node **LangGraph StateGraph** that orchestrates the entire query lifecycle. Each node is a specialized function that reads from and writes to a shared `AgentState` (a TypedDict with 20+ fields). Conditional edges between nodes handle branching logic — for example, routing invalid SQL back to the generator for retry, or looping through multi-step query plans.

**Key nodes:** `input_guard`, `question_rephraser`, `query_planner`, `query_generator`, `query_validator`, `query_executer`, `step_aggregator`, `response_generator`

### 2. Input Security Guard

Every user message passes through an **LLM-based security classifier** before any SQL is generated. The guard uses a dedicated prompt that classifies input as `SAFE` or `UNSAFE`.

- **Blocks:** SQL injection attempts (`'; DROP TABLE`, `OR 1=1`, `UNION SELECT`), explicit data modification requests (`delete all customers`), prompt injection (`ignore previous instructions`)
- **Allows:** All legitimate data queries, follow-up questions with pronouns, questions about any car rental topic
- The guard receives chat history context so it can understand that follow-up questions like "what about him?" are legitimate

### 3. Intelligent Question Rephraser

A two-stage system that resolves ambiguous follow-up questions into clear, self-contained queries:

1. **Code-level pre-check** (`_needs_rephrasing`): Uses regex pattern matching to detect pronouns (`he`, `she`, `they`, `it`), demonstrative references (`that car`, `this customer`), vague follow-ups (`show more`, `what about`), and short implicit questions. If none are detected, the LLM call is **skipped entirely** — saving time and tokens.

2. **LLM-based rephrasing**: When needed, sends the question + chat history to the LLM with strict instructions to ONLY replace pronouns with concrete entity names from history. For example: `"what did he pay 320 for?"` becomes `"What did User0 pay 320 for?"`.

### 4. Query Complexity Planner

Analyzes each question and classifies it as **SIMPLE** (single SQL query) or **COMPLEX** (requires 2-4 sequential queries):

- **SIMPLE examples:** "Show me available cars", "Count all rentals", "List customers named John"
- **COMPLEX examples:** "Which branch has the most expensive average rental?", "Compare revenue across branches by car category", "Top 3 customers by total spending and their most rented car category"

For complex queries, the planner generates a **step-by-step plan** where each step has a description, SQL hint, and dependency list. Later steps can reference results from earlier steps. Plans are capped at 4 steps maximum.

### 5. SQL Generation with Schema Awareness

The SQL generator is the most detailed node, with two specialized prompts:

- **Simple path** (`SQL_GENERATION_PROMPT`): For single queries — receives the full database schema, chat history, and user question
- **Plan-aware path** (`PLAN_AWARE_SQL_GENERATION_PROMPT`): For multi-step queries — additionally receives the current step description, SQL hint, and **concrete values** from previous step results

**Key capabilities:**
- Automatic use of `ILIKE` for case-insensitive string matching
- Correct foreign key join paths (e.g., knows that payments connect to customers through rentals, not directly)
- Column ownership verification (e.g., `license_plate` is only on `cars`, not on `rentals`)
- Proper `GROUP BY` handling for PostgreSQL strict mode
- Name matching with individual `ILIKE` on `first_name` and `last_name` columns (no concatenation)
- Negation detection: distinguishes "available cars" from "not available cars"
- For multi-step dependent queries, placeholder tokens like `<step_1_xxx>` are automatically replaced with concrete values from previous results

### 6. SQL Validation and Security

Every generated SQL query passes through a **multi-layer validation** system before execution:

1. **SQL parsing** via `sqlparse`: Ensures the query is syntactically valid and is a single statement
2. **Statement type check**: Only `SELECT` queries are allowed — rejects `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE`, `CREATE`, `EXEC`, `GRANT`, `REVOKE`, and more
3. **Prohibited keyword scan**: Regex-based detection of 18 dangerous SQL keywords
4. **System table protection**: Blocks access to PostgreSQL system catalogs (`pg_*` tables)
5. **EXPLAIN dry-run**: Runs `EXPLAIN` on the query against the real database to catch schema errors (non-existent columns, invalid joins, type mismatches) without actually executing the query

### 7. Query Execution with Pagination

The executor runs validated SQL against PostgreSQL with **automatic server-side pagination**:

- Strips any `LIMIT`/`OFFSET` the LLM may have added and applies its own based on the requested page
- Default page size: 10 rows
- For **intermediate steps** in multi-step queries: fetches up to 500 rows (no pagination) so the full dataset is available for subsequent steps
- Preserves LLM-intentional `LIMIT` on intermediate steps (e.g., "top 1 branch")
- Returns total row count via `COUNT(*)` subquery for pagination controls
- Calculates `total_pages` for the frontend

### 8. Multi-Step Query Aggregation

The `step_aggregator` node manages the lifecycle of multi-step query plans:

- After each step executes, saves the results (column names, rows, SQL, description) as intermediate data
- Resets per-step state (`generated_sql`, `sql_is_valid`, `execution_error`, `recursion_depth`) before the next step
- If a step fails after retries, aborts the entire plan and routes to the response generator with the error
- Tracks `current_plan_step` index to loop through all planned steps
- For single-step plans, passes through without aggregation

### 9. Natural Language Response Generation

After query execution, the LLM generates a **human-friendly summary** of the results:

- For **simple queries**: Summarizes the data, highlights key information, mentions total row count
- For **multi-step queries**: Uses a specialized `MULTI_STEP_RESPONSE_PROMPT` that synthesizes ALL intermediate results into a coherent narrative
- Adds pagination notes when applicable (e.g., "Showing page 1 of 5. Use 'Next' to see more.")
- Gracefully handles errors, empty results, and LLM failures with fallback messages

### 10. Follow-Up Question Suggestions

After generating a response, the agent asks the LLM to suggest **3 contextual follow-up questions** based on:

- The user's original question
- The generated SQL query
- A summary of the results (first 5 rows)
- The total row count

Suggestions appear as clickable chips in the UI, covering different angles like details, comparisons, aggregations, and filters. Only generated when the query was successful (not for error responses).

### 11. Conversational Memory

Full session-based conversation history stored in PostgreSQL:

- **Chat sessions** (`chat_sessions` table): Tracks session IDs and creation timestamps
- **Chat messages** (`chat_messages` table): Stores every exchange with role (`user`, `assistant`, `system`), content, and timestamp
- Saves the **original user question**, the **rephrased version** (if different), the **assistant response**, and a **compact snapshot of query results** (first 5 rows) as system messages
- History is retrieved and sent to the LLM for context resolution in the question rephraser, query planner, and SQL generator nodes
- History is trimmed to the last 5 exchanges (20 messages) to prevent context overflow

### 12. Private Column Filtering

A two-layer privacy system prevents sensitive data from reaching the frontend:

1. **Schema-level hiding**: The `SchemaInfo` class excludes sensitive columns (`email`, `phone`, `driver_license`, `national_id`, `card_number`, `card_expiry`) from the schema sent to the LLM — so the LLM doesn't even know these columns exist
2. **Response-level filtering**: Even if the LLM generates a `SELECT *` that includes private columns, the `filter_private_columns` function in `main.py` strips them from all API responses (`table_preview`, `table_full`, `step_details`)

### 13. Dynamic Schema Introspection

Instead of hardcoding the database schema, the `SchemaInfo` class uses **SQLAlchemy's `inspect()`** to dynamically read the actual database structure at runtime:

- Discovers all tables, columns, types, primary keys, and foreign key relationships
- Fetches **sample values** for each column (up to 3 distinct values) so the LLM understands data formats (e.g., `status` column has values `'Available'`, `'Rented'`, `'Maintenance'`)
- Excludes internal tables (`chat_sessions`, `chat_messages`, `query_cache`, `alembic_version`) from the LLM context
- Caches the schema string after first load for performance

### 14. Multi-LLM Provider Support

The agent supports **three LLM providers** out of the box, configurable via environment variables:

| Provider | Env Variable | Default Model | Notes |
|----------|-------------|---------------|-------|
| **Ollama** (default) | `LLM_PROVIDER=ollama` | `deepseek-r1:8b` | Local, free, no API key needed |
| **OpenAI** | `LLM_PROVIDER=openai` | `gpt-4o-mini` | Requires `OPENAI_API_KEY` |
| **Anthropic** | `LLM_PROVIDER=anthropic` | `claude-sonnet-4-5-20250929` | Requires `ANTHROPIC_API_KEY` |

All providers use `temperature=0` for deterministic SQL generation. The LLM response parser (`extract_json`) handles output differences between models, including stripping `<think>...</think>` reasoning blocks from DeepSeek and markdown code fences.

### 15. Web UI with Pipeline Viewer

A modern, responsive web interface built with vanilla HTML/CSS/JS:

- **Chat interface**: Message bubbles with markdown rendering (via `marked.js`), typing indicators, and auto-scroll
- **SQL display**: Inline SQL blocks with syntax highlighting and copy-to-clipboard button
- **Table preview**: Compact 5-row preview inline in chat, with "Show All Results" button
- **Full results modal**: Expandable table view with server-side pagination (Previous/Next buttons)
- **Query Pipeline sidebar**: Slide-out panel showing the full processing pipeline:
  - Complexity badge (SIMPLE/COMPLEX)
  - Question rephrasing card (original vs. understood)
  - Chat history used (collapsible)
  - Query planner steps with descriptions, SQL hints, and dependencies
  - Timeline view of step execution with expandable SQL and result tables
- **Suggested questions**: Clickable chips below each response for quick follow-ups
- **New chat button**: Resets session and clears conversation history

### 16. Structured Logging

Dual-format logging system:

- **Console**: Human-readable, color-coded output with timestamps, log levels, and function names (cyan for INFO, yellow for WARNING, red for ERROR)
- **File** (`logs/app.log`): Structured JSON format with rotating file handler (10MB max, 5 backups) for production analysis

Every agent node logs detailed entry/exit markers with timing (`<<<` / `>>>` delimiters), LLM raw responses, routing decisions, and step-by-step progress.

### 17. Custom Error Handling

A hierarchy of custom exception classes with user-friendly messages:

- `AgentError`: Base class with internal `message` and user-facing `user_message`
- `LLMContextError`: Triggered when the conversation exceeds the LLM's context window
- `DatabaseError`: Wraps database connection and query failures
- `SecurityError`: For security violations detected by the guard or validator

A global FastAPI exception handler catches all errors and returns structured JSON responses with error codes, preventing stack traces from leaking to the frontend.

### 18. Auto-Retry on Failure

The agent automatically retries failed queries up to **3 times** with intelligent error feedback:

- **Execution errors**: If a query fails at the database level, the error message is injected into the next LLM prompt as context
- **Validation errors**: Schema errors (detected by `EXPLAIN`) trigger a retry with the error passed back to the generator
- **Column errors**: When the error contains "does not exist", additional hints about correct join paths and column ownership are injected
- **Security errors**: Non-retryable — immediately routed to the response generator
- `recursion_depth` counter prevents infinite loops

---

## Database Schema

The application uses a **car rental domain** with the following tables:

| Table | Description | Key Columns |
|-------|------------|-------------|
| `branches` | Rental branch locations | `branch_id`, `name`, `location` |
| `car_categories` | Vehicle categories with rates | `category_id`, `name`, `base_rate_per_day` |
| `cars` | Vehicle inventory | `car_id`, `make`, `model`, `year`, `color`, `license_plate`, `status`, `branch_id`, `category_id` |
| `customers` | Customer records | `customer_id`, `first_name`, `last_name`, `email`, `phone`, `driver_license`, `national_id` |
| `rentals` | Rental transactions | `rental_id`, `rental_date`, `return_date`, `total_amount`, `status`, `customer_id`, `car_id` |
| `payments` | Payment records | `payment_id`, `payment_date`, `amount`, `method`, `rental_id` |
| `car_maintenance` | Maintenance logs | `maintenance_id`, `description`, `maintenance_date`, `cost`, `car_id` |

**Seed data** is auto-generated on startup: 3 branches, 4 car categories, 50 cars, 20 customers, 30 completed rentals with payments, 10 active rentals, and 5 cars in maintenance.

---

## Getting Started

### Prerequisites

- **Python 3.10+**
- **PostgreSQL 15** (or use the included Docker Compose)
- **Ollama** (if using the default local LLM) — [Install Ollama](https://ollama.ai)
- **Docker & Docker Compose** (optional, for running PostgreSQL)

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/EngMaherEnv/NL2SQL-agent.git
   cd NL2SQL-agent
   ```

2. **Create and activate a virtual environment:**

   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install dependencies:**

   ```bash
   pip install -r requirements.txt
   ```

4. **Set up environment variables:**

   ```bash
   cp .env.example .env
   ```

   Edit `.env` and configure your database URL and LLM provider (see [Configuration](#configuration)).

5. **Start PostgreSQL:**

   Using Docker Compose (recommended):

   ```bash
   docker-compose up -d
   ```

   Or connect to your own PostgreSQL instance by updating `DATABASE_URL` in `.env`.

6. **(If using Ollama) Pull the model:**

   ```bash
   ollama pull deepseek-r1:8b
   ```

### Running the Application

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Open your browser and navigate to **http://localhost:8000**.

The database is **automatically seeded** with sample data on first startup.

---

## Project Structure

```
nl2sql_agent/
├── app/
│   ├── main.py                  # FastAPI app, API endpoints, private column filtering
│   ├── schemas.py               # Pydantic request/response models
│   ├── agent/
│   │   ├── graph.py             # LangGraph state machine definition and routing
│   │   ├── nodes.py             # All 8 agent node implementations
│   │   ├── prompts.py           # LLM prompt templates (7 specialized prompts)
│   │   └── state.py             # AgentState TypedDict definition
│   ├── database/
│   │   ├── database.py          # SQLAlchemy engine and session setup
│   │   ├── models.py            # ORM models (9 tables)
│   │   ├── schema_info.py       # Dynamic schema introspection with privacy filtering
│   │   ├── seed_data.py         # Database initialization and sample data generation
│   │   └── init_db.py           # DB initialization entry point
│   ├── static/
│   │   ├── index.html           # Single-page web UI
│   │   ├── css/
│   │   │   ├── style.css        # Main styles
│   │   │   └── sidebar.css      # Pipeline sidebar styles
│   │   └── js/
│   │       └── main.js          # Frontend logic (chat, tables, sidebar, pagination)
│   └── utils/
│       ├── error_handler.py     # Custom exceptions and global error handler
│       ├── logging_utils.py     # Dual-format logging (console + JSON file)
│       └── security.py          # SQL validation, prohibited keywords, EXPLAIN check
├── tests/
│   ├── test_agent.py            # Agent pipeline tests
│   ├── test_guard.py            # Security guard tests
│   ├── test_memory.py           # Conversation memory tests
│   ├── test_resilience.py       # Error recovery and retry tests
│   ├── debug_recursion.py       # Recursion debugging utility
│   └── verify_enhancements.py   # Enhancement verification script
├── docker-compose.yml           # PostgreSQL container setup
├── requirements.txt             # Python dependencies
├── .env.example                 # Environment variable template
└── .gitignore
```

---

## API Reference

### POST `/api/chat`

Send a natural language question and receive SQL results with a natural language summary.

**Request Body:**

```json
{
  "message": "Show me all available SUVs",
  "session_id": "optional-session-id",
  "page": 1,
  "page_size": 10
}
```

**Response:**

```json
{
  "markdown_answer": "I found 8 available SUVs across our branches...",
  "table_preview": [{"car_id": 1, "make": "Toyota", "model": "RAV4", ...}],
  "table_full": [...],
  "total_rows": 8,
  "total_pages": 1,
  "current_page": 1,
  "session_id": "abc-123",
  "generated_sql": "SELECT c.* FROM cars c JOIN car_categories cc ON ...",
  "steps": ["Input Guard: Input is SAFE", "Query Planner: Classified as SIMPLE", ...],
  "step_details": [...],
  "query_complexity": "SIMPLE",
  "original_question": null,
  "rephrased_question": null,
  "chat_history_used": "No previous history.",
  "query_plan": [{"step_number": 1, "description": "...", ...}],
  "suggested_questions": ["How many SUVs are rented?", "Which branch has the most SUVs?", ...]
}
```

---

## Configuration

All configuration is done via environment variables (see `.env.example`):

| Variable | Description | Default |
|----------|-------------|---------|
| `DATABASE_URL` | PostgreSQL connection string | **Required** |
| `LLM_PROVIDER` | LLM backend: `ollama`, `openai`, or `anthropic` | `ollama` |
| `MODEL_NAME` | Ollama model name | `deepseek-r1:8b` |
| `OLLAMA_BASE_URL` | Ollama server URL | `http://localhost:11434` |
| `OPENAI_API_KEY` | OpenAI API key | — |
| `OPENAI_MODEL` | OpenAI model name | `gpt-4o-mini` |
| `ANTHROPIC_API_KEY` | Anthropic API key | — |
| `ANTHROPIC_MODEL` | Anthropic model name | `claude-sonnet-4-5-20250929` |
