# rag.py — RAG Question Answering engine (Streaming + Hybrid Search)
# Retrieves relevant chunks using Hybrid Search (Semantic + FTS5 + RRF)
# and streams the Gemini answer token-by-token via Server-Sent Events.

import json
import logging
import uuid
from typing import Generator

import google.generativeai as genai
from groq import Groq

import database
from config import GEMINI_API_KEY, GEMINI_CHAT_MODEL, TOP_K, GROQ_API_KEY, GROQ_CHAT_MODEL
from ingest import embed_query

logger = logging.getLogger(__name__)

genai.configure(api_key=GEMINI_API_KEY)

# Initialize Groq client
if GROQ_API_KEY:
    groq_client = Groq(api_key=GROQ_API_KEY)
else:
    groq_client = None

# In-memory chat history store: { session_id: [{role, content}] }
_chat_histories: dict[str, list[dict[str, str]]] = {}


# ── Prompt Builder ────────────────────────────────────────────────────────────

def _build_prompt(question: str, context_chunks: list[dict], available_files: list[str] = None) -> str:
    """
    Construct the RAG prompt sent to Gemini.

    RAG Prompt Pattern:
      System instruction → Context chunks → Chat history → Current question

    The instruction tells Gemini to ONLY answer from the context.
    This prevents hallucination and ensures answers cite real content.
    """
    context_text = "\n\n---\n\n".join(
        f"{c['text']}"
        for c in context_chunks
    )

    file_context = ""
    if available_files:
        file_list_str = "\n".join(f"- {f}" for f in available_files)
        file_context = f"\n\nNOTE: The user has selected 'All Documents'. They currently have the following files uploaded:\n{file_list_str}\n\nIf their question is vague (like 'explain' or 'summarize') and your retrieved context only covers one document, make sure to tell them you are summarizing [Document A] and ask if they also want a summary of [Document B, C, etc.]."

    prompt = f"""You are an expert AI assistant specialized in reading and explaining uploaded documents. You ONLY answer based on the document context provided below.

STRICT RULES — follow these without exception:
1. **Only use the CONTEXT below** — never use your training knowledge to answer factual questions.
2. **If the question is NOT covered by the context**, say clearly: "This information is not available in your uploaded document. Please switch to 🌐 **Web Search mode** for questions about current events, people, news, or general knowledge."
3. **Never guess or hallucinate facts** — if the document doesn't say it, you don't know it.
4. **Match the user's level exactly** — if the user says "I am a beginner", "I am a student", or asks for "the basics", DO NOT output complex formulas or advanced jargon from the document. Simplify everything to exactly the level they asked for.
5. **For document-related questions**, answer in a professional, educational tone with real-world examples and practical suggestions where helpful.
6. **Use rich Markdown formatting** — bold key terms, bullet points, tables, and diagrams when they help explain the content.
7. **Never cite page numbers or source numbers** — just deliver the clean answer.{file_context}

CONTEXT FROM DOCUMENT:
{context_text}

QUESTION: {question}

ANSWER (based strictly on the document above):"""
    return prompt


# ── SSE Helper ────────────────────────────────────────────────────────────────

def _sse(event: str, data: dict) -> str:
    """Format a single Server-Sent Event string."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


# ── Core Streaming RAG Function ───────────────────────────────────────────────

def stream_answer(
    question: str,
    session_id: str | None = None,
    filename_filter: str | None = None,
    user_id: str = "anonymous",
) -> Generator[str, None, None]:
    """
    Full RAG pipeline that streams the answer as Server-Sent Events (SSE).

    Steps:
      1. Embed the user's question using Gemini embeddings
      2. Hybrid Search: FTS5 keyword search + semantic vector search, fused via RRF
      3. Build a prompt containing those chunks as context
      4. Stream the Gemini response token-by-token
      5. Send a final 'done' event with sources and session_id

    Yields:
        SSE-formatted strings ready to be sent to the browser.
    """
    if not question.strip():
        yield _sse("error", {"message": "Question cannot be empty."})
        return

    session_id = session_id or str(uuid.uuid4())
    logger.info("RAG similarity stream: '%s' (session=%s)", question[:80], session_id)

    # Step 1: Embed the question
    try:
        query_embedding = embed_query(question)
    except Exception as e:
        logger.exception("Embedding failed")
        yield _sse("error", {"message": f"Embedding failed: {e}"})
        return

    # Step 2: Semantic Vector Search
    chunks = database.similarity_search(
        query_embedding=query_embedding,
        top_k=TOP_K,
        filename_filter=filename_filter,
        user_id=user_id,
    )

    if not chunks:
        yield _sse("token", {"text": "No documents have been uploaded yet. Please upload a PDF, TXT, or DOCX file first."})
        yield _sse("done", {"sources": [], "session_id": session_id})
        return

    # Step 3: Build the RAG prompt
    available_files = None
    if filename_filter is None:
        try:
            available_files = database.list_files(user_id=user_id)
        except Exception as e:
            logger.error("Failed to list files: %s", e)
            
    prompt = _build_prompt(question, chunks, available_files=available_files)

    # Append conversation history if session exists
    messages = []
    
    # System/RAG prompt goes first as the system message
    messages.append({"role": "system", "content": prompt})

    if session_id in _chat_histories:
        history = _chat_histories[session_id][-6:]  # Last 3 turns
        for msg in history:
            messages.append({"role": msg["role"], "content": msg["content"]})
            
    # Add current user question
    messages.append({"role": "user", "content": question})

    # Step 4: Stream Groq response
    full_answer = ""

    try:
        if not groq_client:
            raise ValueError("GROQ_API_KEY is not configured.")
            
        response = groq_client.chat.completions.create(
            model=GROQ_CHAT_MODEL,
            messages=messages,
            stream=True,
            temperature=0.2,
        )
        
        for chunk in response:
            content = chunk.choices[0].delta.content
            if content:
                full_answer += content
                yield _sse("token", {"text": content})
                
    except Exception as e:
        logger.exception("Groq streaming failed")
        yield _sse("error", {"message": f"Generation failed: {e}"})
        return

    # Step 5: Save to chat history
    if session_id not in _chat_histories:
        _chat_histories[session_id] = []
    _chat_histories[session_id].append({"role": "user", "content": question})
    _chat_histories[session_id].append({"role": "assistant", "content": full_answer})

    # Build source citations — deduplicate by (filename, page)
    seen = set()
    sources = []
    for chunk in chunks:
        key = (chunk["metadata"].get("filename"), chunk["metadata"].get("page_number"))
        if key not in seen:
            seen.add(key)
            sources.append({
                "filename": chunk["metadata"].get("filename", "unknown"),
                "page": chunk["metadata"].get("page_number", "?"),
                "score": round(chunk["score"], 4),
            })

    # Send final 'done' event with sources and session_id
    yield _sse("done", {"sources": sources, "session_id": session_id})
    logger.info("Stream complete. Sources: %s", sources)


def clear_history(session_id: str) -> None:
    """Clear conversation history for a session."""
    _chat_histories.pop(session_id, None)
    logger.info("Cleared chat history for session '%s'", session_id)
