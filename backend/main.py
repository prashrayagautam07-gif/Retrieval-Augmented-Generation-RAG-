# main.py — FastAPI application entry point
# All HTTP routes are defined here.

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import database
import ingest as ingest_module
import rag as rag_module
import web_search as web_search_module
from auth import get_current_user, verify_google_token, get_or_create_user, create_access_token, init_db
from config import GEMINI_API_KEY, GOOGLE_CLIENT_ID

# ── Logging Setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("main")


# ── App Startup/Shutdown ──────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs code on startup and shutdown."""
    # Startup
    if not GEMINI_API_KEY or GEMINI_API_KEY == "your-gemini-api-key-here":
        logger.warning("⚠️  GEMINI_API_KEY is not set! Set it in backend/.env")
    else:
        logger.info("✅ Gemini API key detected.")

    if not GOOGLE_CLIENT_ID:
        logger.warning("⚠️  GOOGLE_CLIENT_ID is not set! Google login will not work.")
    else:
        logger.info("✅ Google Client ID detected.")

    # Initialize SQLite user database
    init_db()

    logger.info("🚀 RAG API server started.")
    yield
    # Shutdown
    logger.info("🛑 Server shutting down.")


# ── FastAPI App ───────────────────────────────────────────────────────────────

app = FastAPI(
    title="PDF RAG Assistant",
    description="Upload documents and ask questions using Google Gemini.",
    version="2.0.0",
    lifespan=lifespan,
)

# CORS — allows the frontend (HTML file or localhost) to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Request/Response Models ───────────────────────────────────────────────────

class ChatRequest(BaseModel):
    question: str
    session_id: str | None = None
    filename_filter: str | None = None


class WebSearchRequest(BaseModel):
    query: str
    session_id: str | None = None
    filename_filter: str | None = None


class ChatResponse(BaseModel):
    answer: str
    sources: list[dict]
    session_id: str | None


class ClearHistoryRequest(BaseModel):
    session_id: str


class GoogleAuthRequest(BaseModel):
    credential: str  # Google ID token from the frontend


# ── Auth Endpoints ────────────────────────────────────────────────────────────

@app.post("/auth/google", tags=["Auth"])
async def google_login(request: GoogleAuthRequest):
    """
    Verify a Google ID token and return an API session token (JWT).

    The frontend sends the Google credential here after the user clicks
    'Sign in with Google'. We verify it, create/update the user in our
    database, and return our own JWT for subsequent API calls.
    """
    # 1. Verify the Google token
    google_user = verify_google_token(request.credential)

    # 2. Create or update user in our SQLite DB
    user = get_or_create_user(
        google_id=google_user["sub"],
        email=google_user["email"],
        name=google_user["name"],
        picture=google_user["picture"],
    )

    # 3. Issue our own JWT
    token = create_access_token(user)

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "email": user["email"],
            "name": user["name"],
            "picture": user["picture"],
        },
    }


@app.get("/auth/me", tags=["Auth"])
async def get_me(current_user: dict = Depends(get_current_user)):
    """Return the currently authenticated user's info."""
    return {
        "sub": current_user["sub"],
        "email": current_user["email"],
        "name": current_user["name"],
        "picture": current_user.get("picture", ""),
    }


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/health", tags=["System"])
async def health_check():
    """Health check endpoint. Returns 200 if healthy."""
    stats = database.get_stats()
    return {
        "status": "healthy",
        "version": "2.0.0",
        "gemini_configured": bool(GEMINI_API_KEY and GEMINI_API_KEY != "your-gemini-api-key-here"),
        "google_auth_configured": bool(GOOGLE_CLIENT_ID),
        "total_chunks": stats["total_chunks"],
        "total_files": stats["total_files"],
    }


@app.post("/upload", tags=["Documents"])
async def upload_document(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """Upload and ingest a document (PDF, TXT, DOCX, PPTX, PNG, JPG, WEBP, GIF). Requires authentication."""
    try:
        content = await file.read()
        content_type = file.content_type or "application/octet-stream"
        filename = file.filename or "unknown"
        user_id = current_user["sub"]

        result = ingest_module.ingest_document(content, content_type, filename, user_id=user_id)

        return {
            "success": True,
            "message": f"Successfully processed '{result.filename}'",
            "filename": result.filename,
            "page_count": result.page_count,
            "chunk_count": result.chunk_count,
            "total_chars": result.total_chars,
        }

    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("Unexpected error during upload")
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")


@app.post("/chat", tags=["Chat"])
async def chat(
    request: ChatRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Ask a question about your uploaded documents.
    Returns a Server-Sent Events (SSE) stream.
    Each event is either:
      - event: token  data: {"text": "..."}
      - event: done   data: {"sources": [...], "session_id": "..."}
      - event: error  data: {"message": "..."}
    """
    try:
        session_id = request.session_id or str(uuid.uuid4())
        user_id = current_user["sub"]

        generator = rag_module.stream_answer(
            question=request.question,
            session_id=session_id,
            filename_filter=request.filename_filter,
            user_id=user_id,
        )

        return StreamingResponse(
            generator,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",  # Disable nginx buffering if deployed
                "Connection": "keep-alive",
            },
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("Unexpected error during chat")
        raise HTTPException(status_code=500, detail=f"Chat failed: {str(e)}")


@app.get("/documents", tags=["Documents"])
async def list_documents(current_user: dict = Depends(get_current_user)):
    """List all documents uploaded by the currently authenticated user."""
    files = database.list_files(user_id=current_user["sub"])
    return {"documents": files, "count": len(files)}


@app.delete("/documents/{filename}", tags=["Documents"])
async def delete_document(
    filename: str,
    current_user: dict = Depends(get_current_user),
):
    """Delete a document. Only the owner can delete their own documents."""
    try:
        deleted = database.delete_by_filename(filename, user_id=current_user["sub"])
        if deleted == 0:
            raise HTTPException(
                status_code=404,
                detail=f"Document '{filename}' not found in your library.",
            )
        return {"success": True, "message": f"Deleted {deleted} chunks for '{filename}'"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error deleting document")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/search", tags=["Chat"])
async def web_search(
    request: WebSearchRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Search the live internet using DuckDuckGo and stream a Gemini-powered summary.
    Returns a Server-Sent Events (SSE) stream identical in format to /chat.
    """
    try:
        generator = web_search_module.web_search_stream(
            query=request.query,
            session_id=request.session_id,
            filename_filter=request.filename_filter,
            user_id=current_user["sub"]
        )
        return StreamingResponse(
            generator,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )
    except Exception as e:
        logger.exception("Unexpected error during web search")
        raise HTTPException(status_code=500, detail=f"Web search failed: {str(e)}")


@app.post("/chat/clear", tags=["Chat"])
async def clear_chat_history(
    request: ClearHistoryRequest,
    current_user: dict = Depends(get_current_user),
):
    """Clear conversation history for a given session."""
    rag_module.clear_history(request.session_id)
    return {"success": True, "message": f"History cleared for session '{request.session_id}'"}


# ── Serve Frontend ────────────────────────────────────────────────────────────

app.mount("/", StaticFiles(directory="../frontend", html=True), name="frontend")

# ── Run directly ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
