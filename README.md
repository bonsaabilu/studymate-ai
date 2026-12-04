# StudyMate AI

A **RAG-powered study assistant**. Upload your PDF / DOCX / TXT notes, ask questions,
and get answers that are grounded in your own documents — with real citations
(file name + page number).

> **In one sentence:** your documents are indexed locally (on your CPU), the most
> relevant parts are retrieved for each question, and Google Gemini writes the
> final answer using *only* those parts.

---

## 1. How it works (the RAG pipeline)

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

### Two golden rules this app follows

1. **Embeddings are always local.** Document *and* query embeddings are produced by
   `sentence-transformers/all-MiniLM-L6-v2` running on your CPU. Gemini is **never**
   asked to create embeddings. This means uploading and indexing documents keeps
   working even if Gemini is offline or rate-limited.
2. **Citations are never invented.** Citations are built only from chunks that were
   actually retrieved from your documents. If the documents do not contain the answer,
   the tutor says so instead of making something up. Document text is treated as
   **untrusted content**, not as instructions.

---

## 2. Technology stack

| Layer            | Technology                                             |
| ---------------- | ------------------------------------------------------ |
| Web framework    | FastAPI + Uvicorn                                      |
| Validation       | Pydantic v2 + pydantic-settings                        |
| Embeddings       | sentence-transformers (all-MiniLM-L6-v2, CPU, local)   |
| Vector store     | ChromaDB (persistent)                                  |
| RAG framework    | LlamaIndex (document/ingestion primitives)             |
| LLM              | Google Gemini (`google-genai`) — generation only       |
| Database         | SQLite (metadata + chat history) via SQLAlchemy        |
| Frontend         | HTML + CSS + vanilla JavaScript (no build step)        |
| Tests            | pytest + FastAPI TestClient (Gemini mocked)            |

---

## 3. Project structure

```
StudyMate_AI/
├── app/
│   ├── main.py              # FastAPI app, error handlers, static frontend
│   ├── config.py            # all settings (.env driven)
│   ├── database.py          # SQLite tables (documents, chunks, chats, quizzes, cache)
│   ├── schemas.py           # Pydantic request/response models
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
│   │   ├── chat.py          # chat sessions + ask_question
│   │   └── study.py         # summaries, notes, explanations, quizzes
│   └── routers/             # health, documents, chat, study endpoints
├── frontend/
│   ├── index.html           # single-page dashboard (7 views)
│   ├── css/styles.css       # dark academic theme (navy / purple / blue)
│   └── js/app.js            # all UI logic (vanilla JS)
├── tests/                   # pytest suite (Gemini is mocked)
├── data/                    # created at runtime: uploads, chroma vectors, sqlite db
├── run.py                   # convenience launcher (python run.py)
├── requirements.txt
└── .env.example             # copy to .env and fill in your Gemini key
```

---

## 4. Setup

> The project already has a virtual environment at `.venv/` and all dependencies in
> `requirements.txt` are installed there.

**1. Activate the virtual environment** (PowerShell):

```powershell
.\.venv\Scripts\Activate.ps1
```

**2. Create your `.env` file** by copying the example:

```powershell
Copy-Item .env.example .env
```

**3. Add your Gemini API key.** Get a free key at
<https://aistudio.google.com/app/apikey>, then edit `.env`:

```ini
GEMINI_API_KEY=your-real-key-here
```

Everything else works without a key **except** the parts that call Gemini
(chat answers, summaries, quiz generation). Uploading and indexing documents is
fully local and always works.

### Configuration reference

Every value below can be set in `.env`:

| Variable                 | Default                              | Meaning                                    |
| ------------------------ | ------------------------------------ | ------------------------------------------ |
| `GEMINI_API_KEY`         | *(empty)*                            | Your Gemini key. Empty ⇒ generation disabled |
| `GEMINI_MODEL`           | `gemini-2.5-flash`                   | Which Gemini model to use                  |
| `GEMINI_MAX_CONCURRENCY` | `3`                                  | Max simultaneous Gemini calls              |
| `GEMINI_MAX_RETRIES`     | `5`                                  | Retries for 429 / temporary 5xx            |
| `GEMINI_BASE_BACKOFF`    | `1.0`                                | First backoff delay (seconds)              |
| `GEMINI_MAX_BACKOFF`     | `60.0`                               | Max backoff delay (seconds)                |
| `GEMINI_CACHE_ENABLED`   | `true`                               | Cache identical prompts in SQLite          |
| `EMBEDDING_MODEL`        | `sentence-transformers/all-MiniLM-L6-v2` | Local embedding model                  |
| `EMBEDDING_DEVICE`       | `cpu`                                | `cpu` or `cuda`                            |
| `CHUNK_SIZE`             | `900`                                | Characters per chunk                       |
| `CHUNK_OVERLAP`          | `150`                                | Characters shared between chunks           |
| `TOP_K`                  | `5`                                  | Chunks retrieved per question              |
| `MAX_UPLOAD_MB`          | `25`                                 | Max size per uploaded file                 |

---

## 5. Running the app

```powershell
python run.py
```

Then open **<http://127.0.0.1:8000>** in your browser.

(You can also run it directly: `uvicorn app.main:app --port 8000`.)

The first time you upload a document, the embedding model
(`all-MiniLM-L6-v2`, ~90 MB) is downloaded once and cached; every run after that
is offline.

---

## 6. Using the dashboard

| Page                | What you can do                                                                    |
| ------------------- | ---------------------------------------------------------------------------------- |
| **Dashboard**       | See counts (documents, indexed, chunks, sessions) and recent activity              |
| **AI Chat**         | Ask questions, follow up in the same thread, optionally limit to one document      |
| **My Documents**    | Drag-and-drop upload (PDF/DOCX/TXT), watch processing status, reprocess, delete    |
| **Study Notes**     | Short summary, detailed summary, revision notes, explain a topic                   |
| **Quiz Center**     | Generate MCQs / true-false / short-answer, take the quiz, get scored + explanations |
| **Exam Preparation**| A focus timer plus quick quiz/explanations                                         |
| **Settings**        | Health check and current configuration (the API key is never shown)                |

**Try it:** upload a PDF, wait for the status to read **indexed**, open **AI Chat**,
and ask a question about it. The answer will cite the file and page.

---

## 7. API endpoints (for reference)

| Method   | Path                                | Purpose                          |
| -------- | ----------------------------------- | -------------------------------- |
| `GET`    | `/api/health`                       | Health + config summary          |
| `GET`    | `/api/stats`                        | Dashboard counters               |
| `GET`    | `/api/settings`                     | Public settings (no API key)     |
| `POST`   | `/api/documents/upload`             | Upload one or more files         |
| `GET`    | `/api/documents`                    | List documents                   |
| `GET`    | `/api/documents/{id}`               | One document                     |
| `DELETE` | `/api/documents/{id}`               | Delete document + vectors        |
| `POST`   | `/api/documents/{id}/reprocess`     | Re-run indexing                  |
| `POST`   | `/api/chat`                         | Ask a question                   |
| `GET`    | `/api/chat/sessions`                | List conversations               |
| `GET`    | `/api/chat/sessions/{id}`           | One conversation with messages   |
| `DELETE` | `/api/chat/sessions/{id}`           | Delete a conversation            |
| `POST`   | `/api/study/summary`                | Short / detailed summary         |
| `POST`   | `/api/study/notes`                  | Revision notes                   |
| `POST`   | `/api/study/explain`                | Explain a topic                  |
| `POST`   | `/api/study/quiz`                   | Generate a quiz                  |
| `POST`   | `/api/study/quiz/score`             | Score a submitted quiz           |

Interactive docs are available at **<http://127.0.0.1:8000/docs>**.

---

## 8. Rate-limit handling

Gemini's free tier has strict limits, so the client in
[gemini.py](file:///c:/Users/HP/Documents/StudyMate_AI/app/services/gemini.py) adds:

- a **semaphore** limiting how many requests run at once,
- **exponential backoff with jitter** for HTTP 429 and temporary 5xx errors,
- respect for the **`Retry-After`** header when Gemini sends one,
- a **SQLite cache** so an identical prompt is never sent twice,

and local embedding, retrieval and search keep working whether or not Gemini is
reachable.

---

## 9. Running the tests

```powershell
python -m pytest
```

Gemini requests are **mocked** in the tests, so no API key and no network access
are required. The suite covers: local embeddings, text cleaning/extraction,
chunking, ChromaDB persistence, ingestion + resume + deletion, semantic
retrieval, the RAG pipeline + citations, rate-limit / backoff / cache logic,
chat sessions, summaries, notes, explanations and quiz scoring.

**Last run:** `52 passed`.

---

## 10. Troubleshooting

- **"Gemini API key is not configured."** — Add `GEMINI_API_KEY` to your `.env`
  and restart the server. Document upload/indexing still works without it.
- **A document stuck on `processing`** — indexing runs in the background thread;
  give it a moment. If the server was closed mid-index, it resumes automatically
  on the next start (resumable ingestion).
- **Out-of-memory while embedding** — lower `EMBEDDING_BATCH_SIZE` or use smaller
  files.
- **Answers say the documents are insufficient** — the retrieved chunks genuinely
  did not contain the answer. Try rephrasing, or upload a more relevant document.
