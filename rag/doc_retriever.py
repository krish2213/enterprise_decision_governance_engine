"""Retrieval. The principal company store is shared (it is the user's own company).
Client documents are per run: the run's store is given by EDGE_CLIENT_VECTOR_DIR and
EDGE_CLIENT_COLLECTION. With no run store, nothing is returned (never another run's)."""

import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VECTOR_DIR = os.path.join(BASE_DIR, "vector_store", "principal_company")


def _store(persist_dir: str, collection: str, embeddings=None):
    from langchain_chroma import Chroma

    if embeddings is None:
        from edge.embeddings import get_embedder

        embeddings = get_embedder()
    return Chroma(
        persist_directory=persist_dir, embedding_function=embeddings, collection_name=collection
    )


def retrieve_context(query: str, k: int = 5, embeddings=None):
    db = _store(VECTOR_DIR, "principal_company_docs", embeddings)
    return [d.page_content for d in db.similarity_search(query, k=k)]


def retrieve_client_context(
    query: str, k: int = 5, persist_dir: str = None, collection: str = None, embeddings=None
):
    persist_dir = persist_dir or os.getenv("EDGE_CLIENT_VECTOR_DIR")
    collection = collection or os.getenv("EDGE_CLIENT_COLLECTION")
    if not persist_dir or not collection or not os.path.isdir(persist_dir):
        return []
    db = _store(persist_dir, collection, embeddings)
    return [d.page_content for d in db.similarity_search(query, k=k)]
