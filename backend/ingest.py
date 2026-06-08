# ingest.py — Document ingestion pipeline
# Handles: PDF, TXT, DOCX, PPTX → extract text → chunk → embed → store

import io
import logging
from dataclasses import dataclass
from functools import lru_cache

import google.generativeai as genai
from pypdf import PdfReader
from docx import Document as DocxDocument
from pptx import Presentation
from fastembed import TextEmbedding

import database
from config import (
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    MAX_FILE_BYTES,
    GEMINI_API_KEY,
    GEMINI_CHAT_MODEL,
)

genai.configure(api_key=GEMINI_API_KEY)

logger = logging.getLogger(__name__)

# ── Local Embedding Model ─────────────────────────────────────────────────────
# Uses fastembed (ONNX) — lightweight, no PyTorch, no API key needed.
# Model (BAAI/bge-small-en-v1.5) is ~130 MB, downloaded once and cached.

@lru_cache(maxsize=1)
def _get_embedding_model() -> TextEmbedding:
    logger.info("Loading local fastembed model (BAAI/bge-small-en-v1.5)...")
    model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
    logger.info("Embedding model loaded.")
    return model

SUPPORTED_TYPES = {
    "application/pdf": "pdf",
    "text/plain": "txt",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    # Image types — processed via Gemini Vision
    "image/png": "image",
    "image/jpeg": "image",
    "image/jpg": "image",
    "image/webp": "image",
    "image/gif": "image",
}


# ── Data Model ────────────────────────────────────────────────────────────────

@dataclass
class IngestResult:
    filename: str
    page_count: int
    chunk_count: int
    total_chars: int


# ── Text Extraction ───────────────────────────────────────────────────────────

def _extract_pdf(content: bytes) -> tuple[list[str], int]:
    """Return (page_texts, page_count) from PDF bytes."""
    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted:
        raise ValueError("PDF is password-protected. Remove the password and re-upload.")
    texts = []
    for page in reader.pages:
        text = page.extract_text() or ""
        texts.append(text.strip())
    return texts, len(reader.pages)


def _extract_txt(content: bytes) -> tuple[list[str], int]:
    """Return (page_texts, page_count) from TXT bytes. Treated as a single page."""
    text = content.decode("utf-8", errors="ignore")
    return [text.strip()], 1


def _extract_docx(content: bytes) -> tuple[list[str], int]:
    """Return (page_texts, page_count) from DOCX bytes. Simulates pages (~3000 chars/page)."""
    doc = DocxDocument(io.BytesIO(content))
    pages = []
    current_page_text = []
    current_len = 0
    
    for p in doc.paragraphs:
        text = p.text.strip()
        if not text:
            continue
            
        # Check for explicit page break in the paragraph's runs
        has_page_break = False
        for run in p.runs:
            if 'type="page"' in run._element.xml:
                has_page_break = True
                break
                
        current_page_text.append(text)
        current_len += len(text)
        
        # Start a new page if explicit break or we exceed ~3000 characters
        if has_page_break or current_len > 3000:
            pages.append("\n".join(current_page_text))
            current_page_text = []
            current_len = 0
            
    if current_page_text:
        pages.append("\n".join(current_page_text))
        
    if not pages:
        return [""], 1
        
    return pages, len(pages)


def _extract_pptx(content: bytes) -> tuple[list[str], int]:
    """Return (page_texts, page_count) from PPTX bytes. Treats slides as pages."""
    prs = Presentation(io.BytesIO(content))
    pages = []
    
    for slide in prs.slides:
        slide_text = []
        for shape in slide.shapes:
            if hasattr(shape, "text"):
                text = shape.text.strip()
                if text:
                    slide_text.append(text)
        
        pages.append("\n".join(slide_text))
        
    if not pages:
        return [""], 1
        
    return pages, len(pages)



def _extract_image(content: bytes, content_type: str) -> tuple[list[str], int]:
    """Extract rich text from an image using Gemini Vision."""
    logger.info("Extracting text from image via Gemini Vision...")
    import base64
    image_data = base64.standard_b64encode(content).decode("utf-8")
    model = genai.GenerativeModel(GEMINI_CHAT_MODEL)
    prompt = (
        "You are a document analysis assistant. Carefully examine this image and provide a complete, "
        "detailed description of ALL text, data, diagrams, charts, tables, and visual content present. "
        "Preserve all numbers, names, and factual details exactly as shown. "
        "Format your output in clear Markdown so it can be searched and referenced later."
    )
    response = model.generate_content([
        {"mime_type": content_type, "data": image_data},
        prompt,
    ])
    extracted = response.text.strip()
    if not extracted:
        raise ValueError("Gemini Vision could not extract any content from the image.")
    return [extracted], 1


def extract_text(content: bytes, content_type: str, filename: str) -> tuple[list[str], int]:
    """
    Route to the correct extractor based on file MIME type.

    Returns:
        (page_texts, page_count)  — page_texts is a list, one string per page
    """
    file_type = SUPPORTED_TYPES.get(content_type)
    if not file_type:
        raise ValueError(
            f"Unsupported file type: {content_type}. "
            f"Accepted types: PDF, TXT, DOCX, PPTX."
        )

    if len(content) > MAX_FILE_BYTES:
        mb = len(content) / (1024 * 1024)
        raise ValueError(f"File '{filename}' is {mb:.1f} MB. Maximum allowed is {MAX_FILE_BYTES // (1024*1024)} MB.")

    if file_type == "pdf":
        return _extract_pdf(content)
    elif file_type == "txt":
        return _extract_txt(content)
    elif file_type == "docx":
        return _extract_docx(content)
    elif file_type == "pptx":
        return _extract_pptx(content)
    elif file_type == "image":
        return _extract_image(content, content_type)

    raise ValueError(f"Unknown file type: {file_type}")


# ── Chunking ──────────────────────────────────────────────────────────────────

def chunk_text(text: str) -> list[str]:
    """
    Split text into overlapping chunks.

    Uses a sliding window:
      - Each chunk is CHUNK_SIZE characters
      - Consecutive chunks share CHUNK_OVERLAP characters
    This prevents answers being split across chunk boundaries.
    """
    chunks = []
    start = 0
    step = CHUNK_SIZE - CHUNK_OVERLAP

    while start < len(text):
        chunk = text[start : start + CHUNK_SIZE].strip()
        if chunk:
            chunks.append(chunk)
        start += step

    return chunks


# ── Embedding ─────────────────────────────────────────────────────────────────

def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Generate local embeddings using fastembed (BAAI/bge-small-en-v1.5).
    No API key needed — runs entirely on your machine via ONNX runtime.
    """
    model = _get_embedding_model()
    logger.info("Embedding %d chunks locally...", len(texts))
    embeddings = list(model.embed(texts))
    return [e.tolist() for e in embeddings]


def embed_query(question: str) -> list[float]:
    """
    Generate a local embedding for a single search query.
    """
    model = _get_embedding_model()
    embeddings = list(model.embed([question]))
    return embeddings[0].tolist()


# ── Main Pipeline ─────────────────────────────────────────────────────────────

def ingest_document(content: bytes, content_type: str, filename: str, user_id: str = "anonymous") -> IngestResult:
    """
    Full ingestion pipeline: extract → chunk → embed → store.

    Steps:
      1. Extract text from the document (PDF/TXT/DOCX)
      2. Split each page's text into overlapping chunks
      3. Generate Gemini embeddings for all chunks
      4. Store chunks + embeddings + metadata in the vector DB

    Args:
        content:      Raw bytes of the uploaded file
        content_type: MIME type (e.g. "application/pdf")
        filename:     Original filename (used as document ID)

    Returns:
        IngestResult with statistics about the ingestion
    """
    logger.info("Starting ingestion for '%s'", filename)

    # Step 1: Extract
    page_texts, page_count = extract_text(content, content_type, filename)

    total_text = "\n".join(page_texts)
    if not total_text.strip():
        raise ValueError(
            f"No text could be extracted from '{filename}'. "
            "The document may contain only images or be empty."
        )

    # Step 2: Chunk — track which page each chunk came from
    all_chunks: list[str] = []
    all_metadatas: list[dict] = []

    for page_num, page_text in enumerate(page_texts, start=1):
        if not page_text.strip():
            continue

        page_chunks = chunk_text(page_text)
        for idx, chunk in enumerate(page_chunks):
            all_chunks.append(chunk)
            all_metadatas.append({
                "filename": filename,
                "page_number": page_num,
                "chunk_index": len(all_chunks) - 1,
            })

    if not all_chunks:
        raise ValueError(f"No chunks generated from '{filename}'.")

    logger.info("Generated %d chunks from %d pages", len(all_chunks), page_count)

    # Step 3: Embed
    embeddings = embed_texts(all_chunks)

    # Step 4: Store (with user_id scoping)
    database.add_documents(all_chunks, embeddings, all_metadatas, user_id=user_id)

    result = IngestResult(
        filename=filename,
        page_count=page_count,
        chunk_count=len(all_chunks),
        total_chars=sum(len(c) for c in all_chunks),
    )
    logger.info(
        "Ingestion complete for '%s': %d chunks stored", filename, result.chunk_count
    )
    return result
