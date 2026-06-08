# web_search.py — Web Search Agent using Tavily + Groq
# Searches the live internet and streams a Groq-powered summary back to the UI.
# Supports conversation memory (session history) for consistent follow-up questions.

import json
import logging
import uuid
import os
from typing import Generator

from dotenv import load_dotenv
from tavily import TavilyClient
from groq import Groq

from config import GROQ_API_KEY, GROQ_CHAT_MODEL

# 1. Load environment variables (TAVILY_API_KEY)
load_dotenv()

logger = logging.getLogger(__name__)

# 2. Automatically initialize TavilyClient
try:
    tavily_client = TavilyClient()
except Exception as e:
    logger.error(f"Failed to initialize TavilyClient: {e}. Check TAVILY_API_KEY.")
    tavily_client = None

if GROQ_API_KEY:
    groq_client = Groq(api_key=GROQ_API_KEY)
else:
    groq_client = None

# ── Web Search Session Memory ─────────────────────────────────────────────────
# Keeps last N turns per session so follow-up questions work correctly
_web_histories: dict[str, list[dict]] = {}
MAX_WEB_HISTORY = 6  # last 3 user+assistant turn pairs


# ── SSE Helper ────────────────────────────────────────────────────────────────

def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


# ── Detect vague pronoun queries ──────────────────────────────────────────────
_VAGUE_WORDS = {"this", "it", "that", "these", "those", "here", "the document",
                "the file", "about this", "search this", "search about this"}

def _is_vague_query(query: str) -> bool:
    """Returns True if the query is too vague to search directly (e.g. 'search about this')."""
    q = query.lower().strip()
    return any(v in q for v in _VAGUE_WORDS) and len(q.split()) <= 6


# ── Tavily Search Wrapper ─────────────────────────────────────────────────────

def search_the_web(query: str, max_results: int = 5) -> str:
    """
    Wraps the Tavily search logic.
    Returns a RAG-optimized string containing search context.
    """
    if not tavily_client:
        raise ValueError("TavilyClient is not initialized. Is TAVILY_API_KEY set in your .env?")
        
    try:
        context = tavily_client.get_search_context(query=query, max_results=max_results)
        return context
    except Exception as e:
        logger.exception("Tavily search failed.")
        raise RuntimeError(f"Tavily search API error: {e}")


# ── Web Search Stream ─────────────────────────────────────────────────────────

def web_search_stream(
    query: str,
    session_id: str | None = None,
    filename_filter: str | None = None,
    user_id: str = "anonymous",
) -> Generator[str, None, None]:
    """
    Full Web Search pipeline with conversation memory:
      0. Resolve vague queries (e.g. 'search about this') using document context ONLY when needed.
      1. Use chat history to understand follow-up questions (e.g. 'what about portugal?')
      2. Search Tavily for the resolved query
      3. Stream Groq-powered answer with history context
      4. Save turn to session memory
    """
    session_id = session_id or str(uuid.uuid4())
    logger.info("Web search session=%s raw query='%s'", session_id, query[:80])

    search_query = query

    # Step 0: Only use document context when query is vague ("search about this", "explain it")
    if _is_vague_query(query) and filename_filter and groq_client:
        try:
            from database import _get_conn
            with _get_conn() as conn:
                rows = conn.execute(
                    "SELECT text FROM vectors WHERE user_id=? AND filename=? LIMIT 3",
                    (user_id, filename_filter)
                ).fetchall()
                if rows:
                    document_context = " ".join([r["text"] for r in rows])
                    res = groq_client.chat.completions.create(
                        model=GROQ_CHAT_MODEL,
                        messages=[
                            {"role": "system", "content": "You are a search query generator. Given a document snippet, produce a concise 3-6 word web search query about its main topic. Output ONLY the query — no quotes, no explanation."},
                            {"role": "user", "content": f"Document:\n{document_context[:800]}\n\nUser said: {query}\n\nSearch query:"}
                        ]
                    )
                    search_query = res.choices[0].message.content.strip().strip('"').strip("'")
                    logger.info("Resolved vague query to: '%s'", search_query)
        except Exception as e:
            logger.error("Failed to resolve vague query: %s", e)

    # Step 1: Build full query using conversation history for follow-ups
    history = _web_histories.get(session_id, [])
    if history and groq_client and not _is_vague_query(query):
        try:
            # Ask Groq to rewrite the query with conversation context
            history_text = "\n".join(
                f"{m['role'].upper()}: {m['content'][:200]}" for m in history[-4:]
            )
            res = groq_client.chat.completions.create(
                model=GROQ_CHAT_MODEL,
                messages=[
                    {"role": "system", "content": "You are a search query rewriter. Given a conversation history and a new user message, rewrite it into a clear, self-contained web search query. If the message is already clear and self-contained, return it unchanged. Output ONLY the query — no quotes, no explanation."},
                    {"role": "user", "content": f"Conversation so far:\n{history_text}\n\nNew user message: {query}\n\nSearch query:"}
                ]
            )
            resolved = res.choices[0].message.content.strip().strip('"').strip("'")
            if resolved and resolved.lower() != query.lower():
                logger.info("Resolved follow-up '%s' -> '%s'", query, resolved)
                search_query = resolved
        except Exception as e:
            logger.error("Failed to resolve follow-up query: %s", e)

    # Step 2: Search Tavily
    try:
        context = search_the_web(search_query, max_results=5)
    except Exception as e:
        yield _sse("error", {"message": f"Web search failed: {e}"})
        return

    if not context or context.strip() == "[]":
        yield _sse("token", {"text": "No web results found for that query. Try rephrasing your question."})
        yield _sse("done", {"sources": [], "session_id": session_id, "type": "web"})
        return

    # Step 3: Build system prompt
    system_prompt = f"""You are an expert AI research assistant and tutor. Give the user a clear, insightful, and complete answer using the live web search results below.

Guidelines:
- **Answer from the web results first** — always ground your response in what was found.
- **Match the user's level exactly** — if the user says "I am a beginner", "I am a student", or asks for "the basics", DO NOT output complex formulas or advanced jargon from the web results. Simplify everything to exactly the level they asked for.
- **Add real-life examples** — make abstract concepts concrete with relatable scenarios or analogies.
- **Give practical suggestions** — if the user is asking how to do something, offer actionable steps and best practices.
- **Use rich Markdown** — bold key terms, bullet lists for steps, tables for comparisons, code blocks for technical content.
- **Draw diagrams when helpful** — ASCII art or markdown tables to explain processes or flows.
- **Be a knowledgeable mentor** — write like an expert explaining to a curious student.
- **If results don't fully cover the question** — say so and fill in from your own knowledge.
- **CRITICAL — Never be a yes-man**: If the user claims something that contradicts your search results, politely but firmly explain what the evidence shows. Do NOT change your answer just because the user pushes back.

WEB SEARCH RESULTS CONTEXT:
{context}"""

    # Step 4: Stream Groq response with conversation history
    messages = [{"role": "system", "content": system_prompt}]
    # Add last 3 turns of history for context
    messages.extend(history[-MAX_WEB_HISTORY:])
    messages.append({"role": "user", "content": query})

    full_answer = ""
    try:
        if not groq_client:
            raise ValueError("GROQ_API_KEY is not configured.")

        response = groq_client.chat.completions.create(
            model=GROQ_CHAT_MODEL,
            messages=messages,
            stream=True,
            temperature=0.3,
        )
        for chunk in response:
            content = chunk.choices[0].delta.content
            if content:
                full_answer += content
                yield _sse("token", {"text": content})
    except Exception as e:
        logger.exception("Groq web search streaming failed")
        yield _sse("error", {"message": f"Generation failed: {e}"})
        return

    # Step 5: Save this turn to session history
    if session_id not in _web_histories:
        _web_histories[session_id] = []
    _web_histories[session_id].append({"role": "user", "content": query})
    _web_histories[session_id].append({"role": "assistant", "content": full_answer[:500]})
    # Keep only last N messages
    _web_histories[session_id] = _web_histories[session_id][-MAX_WEB_HISTORY:]

    # Step 6: Send sources in done event
    # Since get_search_context returns a string, we don't have individual source titles.
    # We provide a placeholder to satisfy the UI's expectation.
    sources = [
        {
            "title": "Tavily Search Context",
            "url": "https://tavily.com",
            "snippet": "Web results aggregated and optimized by Tavily Search.",
        }
    ]
    yield _sse("done", {"sources": sources, "session_id": session_id, "type": "web"})
    logger.info("Web search complete. session=%s", session_id)
