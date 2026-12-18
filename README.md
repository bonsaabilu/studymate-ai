# StudyMate AI

A **RAG-powered study assistant** with real user accounts, an administrator
dashboard and an autonomous AI agent. Upload your PDF / DOCX / TXT notes, ask
questions, and get answers grounded in your own documents — with real citations
(file name + page number).

> **In one sentence:** your documents are indexed locally (on your CPU), the most
> relevant parts are retrieved for each question, and Google Gemini writes the
> final answer using *only* those parts — behind a secure, multi-user web app.

---

## 1. Overview and purpose

StudyMate AI is a complete, self-hostable study platform. It combines:

- a **retrieval-augmented generation (RAG)** pipeline that answers questions from
  your own uploaded material,
- **user accounts** with sign-up, sign-in and profile management,
- an **admin dashboard** for monitoring users, sessions and activity,
- an **AI Agent** that plans multi-step tasks and calls tools autonomously,
- a **light / dark / system** theme system that follows the user across devices.

Everything runs on a normal laptop CPU. The only external service is Google
Gemini, used for text generation; all embeddings and retrieval are local.

## 2. The problem it solves

Generic chatbots answer from their (often outdated) training data — they
hallucinate and cannot cite your notes. Copy-pasting notes into a chatbot loses
structure, and there is no way to know whether the answer is trustworthy.
StudyMate AI fixes that by:

- answering **only** from the documents you upload, with **file + page citations**,
- working **offline** for indexing/retrieval (only generation needs a key),
- adding proper **accounts, roles and monitoring** so a class or team can use it
  together safely,
- giving an **agent** that can chain study tasks ("summarize, then quiz me"),
  not just reply once.

---

## 3. Key features

- **RAG document Q&A** with citations (file name, page, score, snippet).
- **User authentication**: register, sign in, sign out, "remember me".
- **User profile & account settings**: display name, profile picture, password change.
- **Light / Dark / System theme**, persisted per account and per browser.
- **Admin dashboard**: users, sessions, documents, questions and activity.
- **User monitoring**: search, inspect, disable/reactivate, revoke sessions.
- **AI Agent Mode**: plan → call a tool → observe → repeat → answer, with a visible trace.
- **Study tools**: summaries, revision notes, topic explanations, quizzes (generation + scoring).
- **Chat history** stored per user, resumable threads.
- **Local embeddings + ChromaDB** vector store (no document text sent for embedding).
- **Rate-limit resilience**: retries, backoff and a prompt cache for Gemini.

---

## 4. Authentication and registration

- **Register** with full name, email and a password (minimum 8 characters by
  default). A profile row is created for the account automatically.
- **Sign in** with email + password. Optional "remember me" extends the session.
- Sessions are **opaque tokens** stored server-side in `user_sessions` and sent
  as an **HttpOnly cookie** (never readable from JavaScript).
- Passwords are hashed with **bcrypt**; plain-text passwords are never stored.
- The app exposes `GET /api/auth/me` so the frontend always knows who is signed in.

## 5. Admin Dashboard and user monitoring

An administrator can open the **Admin** view to see live, database-backed
statistics (nothing is hard-coded):

- total registered users, total administrators, active users, disabled accounts,
- currently active sessions,
- total uploaded documents and total questions asked,
- recent registrations and a recent-activity feed.

User monitoring lets an admin:

- list all users and **search by name or e-mail**,
- **filter** by status (all / active / disabled),
- open a **user detail** view (creation date, last login, role, status, sessions),
- **disable / reactivate** an account,
- **revoke all sessions** for a user,
- view that user's **activity events**.

The dashboard never returns passwords, password hashes or session tokens —
sessions are reported only as counts.

## 6. User Profile and account settings

Every signed-in user (not just admins) gets a profile menu in the top bar with
**My Profile**, **Account Settings**, **Theme Settings** and **Sign Out**.

The **Profile** page shows an avatar (with initials as a fallback), full name,
email, role (Student/Admin), account creation date, last login and status.

Users can:

- **edit their display name** (validated, 2–80 characters),
- **upload or remove a profile picture** (PNG / JPG / WEBP / GIF, validated by
  file signature; max 2 MB),
- **change their password** by confirming the current one.

E-mail is shown but **not editable** (there is no e-mail-change flow), and users
**cannot change their own role** — that is enforced on the server.

## 7. Light, Dark and System themes

- Three modes: **Light**, **Dark** and **System Default** (follows the OS).
- The choice is applied across the whole app: dashboard, chat, tables, dialogs,
  the profile page and the authentication screens.
- The preference is **saved to the user's account** (`users.theme_preference`)
  so it follows them to any device, and mirrored to `localStorage` as a fast
  fallback.
- An inline script in `<head>` applies the saved theme before the stylesheet
  loads, so there is **no flash of the wrong theme**.

## 8. RAG-based document question answering

```
Upload PDF/DOCX/TXT
        │
        ▼
  Text extraction        (pypdf / python-docx / plain text)
        │
        ▼
   Text cleaning         (fix spacing, smart quotes, join hyphenated lines)
        │
        ▼
     Chunking            (configurable size + overlap)
        │
        ▼
 Local embeddings        (sentence-transformers/all-MiniLM-L6-v2, on CPU)
        │
        ▼
  ChromaDB storage       (persistent vector database)
        │
        ▼
 Semantic retrieval      (find the most similar chunks to the question)
        │
        ▼
  Gemini generation      (answer built ONLY from the retrieved chunks)
        │
        ▼
  Answer + citations     (file name, page, match score, snippet)
```

Two rules the app always follows:

1. **Embeddings are local.** Both document and query embeddings use
   `all-MiniLM-L6-v2` on your CPU. Gemini never creates embeddings, so upload
   and search keep working when Gemini is offline or rate-limited.
2. **Citations are never invented.** Citations come only from chunks actually
   retrieved. If the documents do not contain the answer, the assistant says so.
   Document text is treated as **untrusted content**, never as instructions.

## 9. AI Agent functionality

**AI Agent Mode** (`POST /api/agent`) is a small but real agent: instead of
answering in one shot, it runs a decision loop

```
understand the request → choose ONE tool → run it → observe → repeat (or stop) → answer
```

On each turn Gemini (in JSON mode) returns either a tool call or a final answer.
The observation from a tool is fed back into the next step, up to
`AGENT_MAX_STEPS` (default **6**). The loop ends when it has enough information,
or falls back to its last observation if it runs out of steps.

The tools it can use (each wraps an existing feature):

| Tool                | What it does                                                    |
| ------------------- | --------------------------------------------------------------- |
| `list_documents`    | List the indexed documents and their ids                        |
| `search_documents`  | Grounded RAG answer with real citations from your own files     |
| `summarize`         | Short or detailed summary                                       |
| `make_notes`        | Revision notes                                                  |
| `explain_topic`     | Beginner-friendly, grounded explanation of a topic              |
| `make_quiz`         | A mixed quiz (MCQ / true-false / short answer) you can score    |

The response includes the full **decision trace** (`steps` with thought, tool,
arguments and observation), so the UI can show exactly what the agent did. The
agent is grounded (answers only from tool output) and treats document text as
untrusted. List the tools any time at `GET /api/agent/tools`.

---

## 10. Technologies and frameworks

| Layer            | Technology                                             |
| ---------------- | ------------------------------------------------------ |
| Web framework    | FastAPI + Uvicorn                                      |
| Validation       | Pydantic v2 + pydantic-settings                        |
| Auth             | bcrypt password hashing + opaque HttpOnly cookie sessions |
| Embeddings       | sentence-transformers (all-MiniLM-L6-v2, CPU, local)   |
| Vector store     | ChromaDB (persistent)                                  |
| RAG framework    | LlamaIndex (document/ingestion primitives)             |
| LLM              | Google Gemini (`google-genai`) — generation only       |
| Database         | SQLite via SQLAlchemy                                  |
| Frontend         | HTML + CSS + vanilla JavaScript (no build step)        |
| Tests            | pytest + FastAPI TestClient (Gemini mocked)            |
| Packaging        | requirements.txt, Dockerfile, start.bat                |

## 11. Project architecture and folder structure

```
StudyMate_AI/
├── app/
│   ├── main.py              # FastAPI app, error handlers, mounted static frontend
│   ├── config.py            # all settings (.env driven)
│   ├── database.py          # SQLAlchemy models + lightweight migrations
│   ├── schemas.py           # Pydantic request/response models
│   ├── promote_admin.py     # CLI to grant/remove the admin role
│   ├── rag/
│   │   ├── extractors.py    # PDF / DOCX / TXT text extraction + cleaning
│   │   ├── chunking.py      # split text into overlapping chunks
│   │   ├── embeddings.py    # local embedding service (MiniLM-L6-v2)
│   │   ├── vectorstore.py   # ChromaDB wrapper (add / query / delete)
│   │   ├── ingestion.py     # upload → clean → chunk → embed (resumable)
│   │   ├── retriever.py     # semantic search (question → top-K chunks)
│   │   └── pipeline.py      # prompt building + grounded answer + citations
│   ├── services/
│   │   ├── gemini.py        # resilient Gemini client (retries, cache, concurrency)
│   │   ├── auth.py          # users, password hashing, sessions, role checks
│   │   ├── profile.py       # profile, password change, avatar, theme
│   │   ├── admin.py         # dashboard queries + user management
│   │   ├── activity.py      # activity/audit log helper
│   │   ├── agent.py         # AI Agent decision loop + tools
│   │   ├── chat.py          # chat sessions + ask_question
│   │   └── study.py         # summaries, notes, explanations, quizzes
│   └── routers/             # auth, admin, profile, health, documents, chat, study, agent
├── frontend/
│   ├── index.html           # single-page dashboard (auth, views, profile, admin)
│   ├── css/styles.css       # design tokens, light + dark themes
│   └── js/app.js            # all UI logic (vanilla JS)
├── tests/                   # pytest suite (Gemini is mocked)
├── data/                    # created at runtime: uploads, chroma vectors, avatars, sqlite db
├── run.py                   # convenience launcher (python run.py)
├── requirements.txt
├── pytest.ini
├── Dockerfile
├── start.bat
└── .env.example             # copy to .env and fill in your Gemini key
```

---

## 12. Prerequisites

- **Python 3.10+** (tested on 3.14)
- **Windows / macOS / Linux** — on Windows the commands below use PowerShell
- No GPU required (embeddings run on CPU)
- A free **Google Gemini API key** for generation (optional for indexing/search)

## 13. Installation

### 13.1 Get the code

```powershell
git clone https://github.com/bonsaabilu/studymate-ai.git
cd studymate-ai
```

### 13.2 Create and activate a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

> If PowerShell blocks the activation script, run once:
> `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`

### 13.3 Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

The first time you index a document, the embedding model
(`all-MiniLM-L6-v2`, ~90 MB) downloads once and is cached; later runs are offline.

## 14. Environment variables

Copy the example file and fill in your key:

```powershell
Copy-Item .env.example .env
```

Edit `.env`:

```ini
# --- Gemini ---
GEMINI_API_KEY=your-real-key-here
GEMINI_MODEL=gemini-3.5-flash-lite
```

Get a free key at <https://aistudio.google.com/app/apikey>. Without a key the
app still runs; only text generation (chat, summaries, quizzes, agent answers)
is disabled — upload, indexing, retrieval and search keep working.

Full configuration reference (all optional; defaults shown):

| Variable                 | Default                                      | Meaning                                    |
| ------------------------ | -------------------------------------------- | ------------------------------------------ |
| `GEMINI_API_KEY`         | *(empty)*                                    | Your Gemini key. Empty ⇒ generation disabled |
| `GEMINI_MODEL`           | `gemini-3.5-flash-lite`                      | Which Gemini model to use                  |
| `GEMINI_MAX_CONCURRENCY` | `3`                                          | Max simultaneous Gemini calls              |
| `GEMINI_MAX_RETRIES`     | `5`                                          | Retries for 429 / temporary 5xx            |
| `GEMINI_BASE_BACKOFF`    | `1.0`                                        | First backoff delay (seconds)              |
| `GEMINI_MAX_BACKOFF`     | `60.0`                                       | Max backoff delay (seconds)                |
| `GEMINI_CACHE_ENABLED`   | `true`                                       | Cache identical prompts in SQLite          |
| `AGENT_MAX_STEPS`        | `6`                                          | Max think→act→observe cycles for the agent |
| `EMBEDDING_MODEL`        | `sentence-transformers/all-MiniLM-L6-v2`     | Local embedding model                      |
| `EMBEDDING_DEVICE`       | `cpu`                                        | `cpu` or `cuda`                            |
| `CHUNK_SIZE`             | `900`                                        | Characters per chunk                       |
| `CHUNK_OVERLAP`          | `150`                                        | Characters shared between chunks           |
| `TOP_K`                  | `5`                                          | Chunks retrieved per question              |
| `MAX_UPLOAD_MB`          | `25`                                         | Max size per uploaded file                 |
| `MAX_AVATAR_MB`          | `2`                                          | Max size per profile picture               |
| `AUTH_SESSION_DAYS`      | `14`                                         | Session lifetime with "remember me"        |
| `AUTH_SESSION_HOURS`     | `12`                                         | Session lifetime without it                |
| `AUTH_COOKIE_SECURE`     | `false`                                      | Set `true` when served over HTTPS          |
| `AUTH_MIN_PASSWORD_LENGTH` | `8`                                        | Minimum password length                    |
| `ADMIN_EMAIL`            | *(empty)*                                     | Optional: auto-grant admin to this account on start-up |

## 15. Running the app locally

```powershell
python run.py
```

Then open **<http://127.0.0.1:8000>** in your browser.

You can also run it directly:

```powershell
uvicorn app.main:app --port 8000
```

Interactive API docs are at <http://127.0.0.1:8000/docs>.

**First use:** register an account on the sign-in screen, upload a document,
wait for its status to read **indexed**, then ask a question — the answer will
cite the file and page.

## 16. Creating an administrator account

The admin role can never be granted through the web API (that would be a
privilege-escalation hole). Create it on the machine that hosts the database:

```powershell
# 1. Register the account through the app first, then run one of:

# Grant admin to an existing account:
python -m app.promote_admin you@example.com

# List current administrators:
python -m app.promote_admin --list

# Remove the admin role again:
python -m app.promote_admin --demote you@example.com
```

Alternatively, set `ADMIN_EMAIL=you@example.com` in `.env`; on the next start-up
the matching account is promoted automatically. Sign out and back in so the
browser picks up the new role — the **Admin** entry then appears in the sidebar.

## 17. Running the automated tests

```powershell
python -m pytest
```

Gemini is **mocked** in the tests, so no API key and no network are required, and
the suite runs against a throwaway temporary database (your real `data/` folder
is never touched). The suite covers local embeddings, extraction/cleaning,
chunking, ChromaDB persistence, ingestion/resume/delete, retrieval, the RAG
pipeline, rate-limit/backoff/cache logic, chat, study tools, **authentication
and route protection, the admin dashboard, user profiles, themes and the agent**.

**Last run:** `109 passed`.

## 18. API overview

| Method   | Path                                      | Purpose                                   | Auth |
| -------- | ----------------------------------------- | ----------------------------------------- | ---- |
| `POST`   | `/api/auth/register`                      | Create an account and sign in             | —    |
| `POST`   | `/api/auth/login`                         | Sign in                                   | —    |
| `POST`   | `/api/auth/logout`                        | Sign out                                  | user |
| `GET`    | `/api/auth/me`                            | Current user                              | user |
| `GET`    | `/api/profile/me`                         | Own profile                               | user |
| `PATCH`  | `/api/profile/me`                         | Update display name                       | user |
| `POST`   | `/api/profile/me/avatar`                  | Upload profile picture                    | user |
| `DELETE` | `/api/profile/me/avatar`                  | Remove profile picture                    | user |
| `POST`   | `/api/profile/me/password`                | Change password                           | user |
| `PATCH`  | `/api/profile/me/theme`                   | Save theme (`light`/`dark`/`system`)      | user |
| `GET`    | `/api/admin/overview`                     | Dashboard counters                        | admin |
| `GET`    | `/api/admin/users`                        | List / search users (paged)               | admin |
| `GET`    | `/api/admin/users/{id}`                   | One user's details                        | admin |
| `GET`    | `/api/admin/users/{id}/activity`          | One user's activity                       | admin |
| `POST`   | `/api/admin/users/{id}/disable`           | Disable an account                        | admin |
| `POST`   | `/api/admin/users/{id}/reactivate`        | Reactivate an account                     | admin |
| `POST`   | `/api/admin/users/{id}/revoke-sessions`   | Revoke a user's sessions                  | admin |
| `GET`    | `/api/admin/activity`                     | Recent activity across all users          | admin |
| `GET`    | `/api/health`                             | Health + config summary                   | —    |
| `GET`    | `/api/stats`                              | Dashboard counters                        | —    |
| `GET`    | `/api/settings`                           | Public settings (no key shown)            | —    |
| `POST`   | `/api/documents/upload`                   | Upload one or more files                  | —    |
| `GET`    | `/api/documents`                          | List documents                            | —    |
| `GET`    | `/api/documents/{id}`                     | One document                              | —    |
| `DELETE` | `/api/documents/{id}`                     | Delete document + vectors                 | —    |
| `POST`   | `/api/documents/{id}/reprocess`           | Re-run indexing                           | —    |
| `POST`   | `/api/chat`                               | Ask a question                            | —    |
| `GET`    | `/api/chat/sessions`                      | List conversations                        | —    |
| `GET`    | `/api/chat/sessions/{id}`                 | One conversation with messages            | —    |
| `DELETE` | `/api/chat/sessions/{id}`                 | Delete a conversation                     | —    |
| `POST`   | `/api/study/summary`                      | Short / detailed summary                  | —    |
| `POST`   | `/api/study/notes`                        | Revision notes                            | —    |
| `POST`   | `/api/study/explain`                      | Explain a topic                           | —    |
| `POST`   | `/api/study/quiz`                         | Generate a quiz                           | —    |
| `POST`   | `/api/study/quiz/score`                   | Score a submitted quiz                    | —    |
| `POST`   | `/api/agent`                              | Run the AI agent                          | user |
| `GET`    | `/api/agent/tools`                        | List the agent's tools                    | user |

"Auth: user" means a valid session is required; "admin" means the caller must
also have the administrator role.

## 19. Database information

- **Engine:** SQLite, single file at `data/studymate.db` (created at runtime).
- **Schema (tables):** `users`, `user_sessions`, `documents`, `chunks`,
  `chat_sessions`, `chat_messages`, `study_artifacts`, `llm_cache`,
  `activity_events`.
- **Migrations:** lightweight and additive — on start-up the app checks existing
  columns and `ALTER TABLE ... ADD COLUMN` for any that are missing. No separate
  migration tool is needed and existing data is never destroyed.
- **Runtime folders:** `data/uploads/` (documents), `data/chroma/` (vector store),
  `data/avatars/` (profile pictures). These are created automatically and are
  **git-ignored**.

## 20. Security considerations

- Passwords are stored as **bcrypt hashes**; plain-text passwords are never
  written to the database or the logs.
- Sessions use **random opaque tokens** in an **HttpOnly** cookie (a
  `Bearer` token is also accepted for API clients). Tokens are revocable.
- Admin routes depend on a server-side **`require_admin`** check, so non-admins
  always receive `403` regardless of the UI.
- Users can only read/update **their own** profile — no route accepts another
  user's id, so horizontal privilege escalation is not possible. Role changes are
  rejected on the profile endpoints.
- API responses never include password hashes or session tokens.
- Document text is treated as **untrusted** and cannot issue instructions to the model.
- **Secrets stay out of git.** `.env`, `data/` (database, uploads, vectors,
  avatars) and virtual environments are excluded by `.gitignore`.

## 21. Known limitations

- **SQLite** is used for simplicity; it is not intended for high-concurrency or
  multi-instance deployments.
- **Generation requires a Gemini API key** and network access (indexing/search do not).
- **E-mail is not editable** and there is **no password-reset-by-e-mail** flow yet.
- **Free-tier Gemini rate limits** apply; heavy use may be throttled (the client
  retries with backoff).
- The agent is capped at `AGENT_MAX_STEPS`; very complex requests may stop at
  that limit and return its latest observation.
- Profile pictures are validated by file signature and size, but not scanned for
  content beyond image-format checking.
- CORS is wide-open (`*`) for local development convenience; tighten it before a
  public deployment, and set `AUTH_COOKIE_SECURE=true` behind HTTPS.

## 22. Troubleshooting

- **"Gemini API key is not configured."** — Add `GEMINI_API_KEY` to `.env` and
  restart. Upload/indexing still works without it.
- **A document stuck on `processing`** — indexing runs in a background thread; if
  the server stopped mid-index it resumes automatically on the next start.
- **Out-of-memory while embedding** — lower `EMBEDDING_BATCH_SIZE` or use smaller files.
- **Answers say the documents are insufficient** — the retrieved chunks genuinely
  did not contain the answer; rephrase or upload a more relevant document.
- **Cannot see the Admin view** — your account is not an administrator. Use
  `python -m app.promote_admin you@example.com`, then sign out and back in.

---

## License

This project is provided for educational use. Add a license file if you plan to
distribute it.
