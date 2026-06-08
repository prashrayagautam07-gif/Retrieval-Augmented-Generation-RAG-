# database.py — ChromaDB-backed vector store
# Uses ChromaDB for local persistent vector storage.
# Each chunk is scoped to a user_id for strict multi-user privacy.

import logging
import uuid
from pathlib import Path
from typing import Any

import chromadb

from config import TOP_K

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "chroma_db"

# Initialize ChromaDB PersistentClient
chroma_client = chromadb.PersistentClient(path=str(DB_PATH))

# Create or get collection
# We do not supply an embedding function, so Chroma expects us to provide the embeddings.
collection = chroma_client.get_or_create_collection(name="documents")

logger.info("✅ ChromaDB initialized at %s", DB_PATH)


def init_vector_db():
    """No-op for ChromaDB as initialization happens at module level."""
    pass


def add_documents(
    texts: list[str],
    embeddings: list[list[float]],
    metadatas: list[dict[str, Any]],
    user_id: str = "anonymous",
) -> None:
    """Store text chunks with their embeddings and metadata in ChromaDB."""
    ids = []
    enriched_metadatas = []
    
    for meta in metadatas:
        chunk_id = str(uuid.uuid4())
        ids.append(chunk_id)
        # Ensure user_id is in the metadata for filtering
        meta_copy = meta.copy()
        meta_copy["user_id"] = user_id
        enriched_metadatas.append(meta_copy)
        
    collection.add(
        ids=ids,
        embeddings=embeddings,
        documents=texts,
        metadatas=enriched_metadatas
    )
    logger.info("✅ Stored %d chunks for user '%s'.", len(texts), user_id)


def similarity_search(
    query_embedding: list[float],
    top_k: int = TOP_K,
    filename_filter: str | None = None,
    user_id: str = "anonymous",
) -> list[dict[str, Any]]:
    """Find the top_k most similar chunks using ChromaDB."""
    
    where_clause = {"user_id": user_id}
    if filename_filter:
        # ChromaDB requires $and for multiple conditions
        where_clause = {
            "$and": [
                {"user_id": user_id},
                {"filename": filename_filter}
            ]
        }
        
    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where=where_clause,
        include=["documents", "metadatas", "distances"]
    )
    
    if not results or not results["ids"] or not results["ids"][0]:
        return []
        
    formatted_results = []
    # results format: {"ids": [["id1", "id2"]], "documents": [["doc1", "doc2"]], "metadatas": [["meta1"]], "distances": [[0.1]]}
    for i in range(len(results["ids"][0])):
        formatted_results.append({
            "id": results["ids"][0][i],
            "text": results["documents"][0][i],
            "metadata": results["metadatas"][0][i],
            "score": results["distances"][0][i], # Distance (lower is better, default L2)
        })
        
    return formatted_results


def delete_by_filename(filename: str, user_id: str = "anonymous") -> int:
    """Remove all chunks for a given file belonging to the user."""
    where_clause = {
        "$and": [
            {"user_id": user_id},
            {"filename": filename}
        ]
    }
    
    # We need to count how many are about to be deleted
    existing = collection.get(where=where_clause, include=[])
    count = len(existing["ids"]) if existing and "ids" in existing else 0
    
    if count > 0:
        collection.delete(where=where_clause)
        
    logger.info("🗑️  Deleted %d chunks for '%s' (user: %s)", count, filename, user_id)
    return count


def list_files(user_id: str = "anonymous") -> list[str]:
    """Return sorted list of all unique filenames for this user."""
    results = collection.get(where={"user_id": user_id}, include=["metadatas"])
    
    if not results or not results["metadatas"]:
        return []
        
    filenames = set()
    for meta in results["metadatas"]:
        if meta and "filename" in meta:
            filenames.add(meta["filename"])
            
    return sorted(list(filenames))


def get_stats(user_id: str | None = None) -> dict[str, int]:
    """Return total chunk count and unique file count."""
    if user_id:
        results = collection.get(where={"user_id": user_id}, include=["metadatas"])
        total_chunks = len(results["ids"]) if results and "ids" in results else 0
        
        filenames = set()
        if results and results["metadatas"]:
            for meta in results["metadatas"]:
                if meta and "filename" in meta:
                    filenames.add(meta["filename"])
        total_files = len(filenames)
    else:
        total_chunks = collection.count()
        results = collection.get(include=["metadatas"])
        filenames = set()
        if results and results["metadatas"]:
            for meta in results["metadatas"]:
                if meta and "filename" in meta:
                    filenames.add(meta["filename"])
        total_files = len(filenames)
        
    return {"total_chunks": total_chunks, "total_files": total_files}
