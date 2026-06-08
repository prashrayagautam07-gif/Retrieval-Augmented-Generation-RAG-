# AI Document & Web Search Assistant

A high-performance, full-stack Retrieval-Augmented Generation (RAG) application. This assistant allows users to upload documents (PDFs, Word, PowerPoint, Images) and ask intelligent questions about them, or seamlessly switch to live Web Search to browse the internet for real-time answers.

The frontend is a completely custom, ChatGPT-style vanilla UI with Google Authentication, and the backend leverages a cutting-edge "Frankenstein" AI stack to ensure lightning-fast responses at virtually zero cost.

---

## ⚡ Tech Stack & Architecture

This project cherry-picks the absolute best free-tier and local models available:

### 1. Embeddings & Vector Storage
- **`fastembed`**: Generates embeddings 100% locally on your CPU using the `BAAI/bge-small-en-v1.5` model (no API costs, no rate limits).
- **`chromadb`**: A modern vector database that stores all document embeddings locally and persistently in the `backend/chroma_db` folder.

### 2. Artificial Intelligence
- **`groq`**: Powers the "Brain" of the assistant. It connects to Groq's lightning-fast LPUs to stream answers via Llama-3 almost instantly.
- **`tavily-python`**: The search engine for the live Web Search feature. It returns RAG-optimized internet context for the AI to read.
- **`google-generativeai`**: Powers the "Eyes" of the assistant via Gemini 1.5 Flash, exclusively used to extract rich text, tables, and charts from uploaded image files.

### 3. Backend & Data Parsing
- **`fastapi` & `uvicorn`**: The robust Python server handling streaming Server-Sent Events (SSE) and API routing.
- **`sqlite3`**: Stores user accounts securely.
- **`pypdf`, `python-docx`, `python-pptx`**: Native extraction of text from various document formats.
- **`google-auth` & `PyJWT`**: Secure Google Sign-in and persistent session management.

### 4. Frontend
- **Vanilla HTML/CSS/JS**: A lightweight, responsive, dark-mode UI with zero heavy frameworks.
- **`marked.js` & `highlight.js`**: Renders beautifully formatted markdown and code syntax highlighting.

---

## 🚀 Getting Started

Follow these steps to run the application on your local machine.

### Prerequisites
- Python 3.10+ installed
- Free API keys from [Groq](https://console.groq.com), [Google AI Studio](https://aistudio.google.com), and [Tavily](https://tavily.com).
- A Google Cloud OAuth Client ID (for Google Sign-In).

### 1. Setup the Environment
Clone the repository and set up a Python virtual environment:
```powershell
cd ragproject3/backend
python -m venv venv
.\venv\Scripts\activate
```

### 2. Install Dependencies
Install all the required Python modules:
```powershell
pip install -r requirements.txt
```

### 3. Configure API Keys
Inside the `backend` folder, create a file named `.env` and add your secret keys:
```env
GROQ_API_KEY=your_groq_api_key_here
GEMINI_API_KEY=your_gemini_api_key_here
TAVILY_API_KEY=your_tavily_api_key_here
GOOGLE_CLIENT_ID=your_google_oauth_client_id_here
```

### 4. Start the Server
Run the FastAPI backend server:
```powershell
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

### 5. Open the App
The backend automatically serves the frontend interface! Simply open your web browser and navigate to:
**[http://localhost:8000](http://localhost:8000)**

---

## 📁 Project Structure

```text
ragproject3/
├── backend/
│   ├── main.py          # FastAPI server and route definitions
│   ├── rag.py           # Core RAG logic & Groq streaming implementation
│   ├── ingest.py        # Document parsing, chunking, and local embedding
│   ├── database.py      # ChromaDB setup and vector search functions
│   ├── web_search.py    # Tavily Web Search logic and integration
│   ├── auth.py          # JWT generation and Google Auth handling
│   ├── config.py        # Environment variables and constants
│   └── requirements.txt # Python dependencies
└── frontend/
    ├── index.html       # The ChatGPT-style user interface
    ├── style.css        # Responsive styling and dark mode UI
    └── script.js        # DOM manipulation, SSE streams, and Google Auth
```
