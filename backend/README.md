# 📄 RAG Assistant — Powered by Google Gemini

A production-ready **Retrieval-Augmented Generation (RAG)** chatbot.
Upload PDF, TXT, or DOCX files and ask questions in plain English.

## Tech Stack
| Layer | Technology |
|-------|-----------|
| Backend | Python 3.12 + FastAPI |
| AI | Google Gemini 1.5 Flash |
| Embeddings | Gemini text-embedding-004 |
| Vector DB | Pure Python + NumPy (no C++ required) |
| PDF | pypdf |
| DOCX | python-docx |
| Frontend | HTML + CSS + Vanilla JS |

## Project Structure
```
ragproject3/
├── backend/
│   ├── main.py          ← FastAPI app & all routes
│   ├── rag.py           ← RAG pipeline (retrieve + generate)
│   ├── ingest.py        ← Extract text, chunk, embed, store
│   ├── database.py      ← Vector store (JSON + NumPy)
│   ├── config.py        ← All settings from .env
│   ├── requirements.txt
│   ├── .env             ← Your real secrets (never commit)
│   └── .env.example     ← Template for others
└── frontend/
    ├── index.html
    ├── style.css
    └── script.js
```

## Setup & Run

### Step 1 — Get your free Gemini API key
Go to https://aistudio.google.com/app/apikey and click **Create API Key**.

### Step 2 — Add your key to .env
Open `backend/.env` and replace the placeholder:
```
GEMINI_API_KEY=AIzaSy...your-real-key-here
```

### Step 3 — Create virtual environment
```powershell
cd C:\xampp\htdocs\ragproject3\backend
py -3.12 -m venv venv
```

### Step 4 — Install dependencies
```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Step 5 — Start the backend
```powershell
.\venv\Scripts\python.exe main.py
```
You should see:
```
✅ Gemini API key detected.
🚀 RAG API server started.
INFO: Uvicorn running on http://0.0.0.0:8000
```

### Step 6 — Open the frontend
Open `frontend/index.html` in your browser (double-click it).

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Server health check |
| POST | `/upload` | Upload & ingest a document |
| POST | `/chat` | Ask a question (RAG) |
| GET | `/documents` | List all uploaded documents |
| DELETE | `/documents/{filename}` | Delete a document |
| POST | `/chat/clear` | Clear conversation history |

### Interactive API docs
Visit http://localhost:8000/docs for Swagger UI (auto-generated).

## Supported File Types
- `.pdf` — Text-based PDFs (not scanned images)
- `.txt` — Plain text files
- `.docx` — Microsoft Word documents

## How RAG Works
```
Upload:  PDF → Extract text → Chunk (1000 chars, 200 overlap)
                           → Embed with Gemini → Store in JSON DB

Chat:    Question → Embed question → Cosine similarity search
                 → Top 5 chunks → Build prompt → Gemini → Answer + citations
```
