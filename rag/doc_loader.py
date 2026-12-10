"""Load documents and index them into Chroma with deterministic chunk ids,
so re-indexing the same file updates chunks instead of duplicating them."""

import hashlib
import os

from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VECTOR_DIR = os.path.join(BASE_DIR, "vector_store", "principal_company")


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def load_documents_from_folder(folder_path: str):
    """Return [(file_sha256, filename, [Document, ...]), ...] for PDF/TXT files."""
    loaded = []
    for file in sorted(os.listdir(folder_path)):
        path = os.path.join(folder_path, file)
        lower = file.lower()
        if lower.endswith(".pdf"):
            docs = PyPDFLoader(path).load()
        elif lower.endswith(".txt"):
            docs = TextLoader(path, encoding="utf-8").load()
        else:
            continue
        for d in docs:
            d.metadata["source"] = file  # basename only, no server paths
        loaded.append((_file_sha256(path), file, docs))
    return loaded


def chunk_documents(loaded):
    """Split per file; chunk id = sha256(file content hash + chunk index)."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=150,
        separators=["\n\n", "\n", ". ", " ", ""],
        length_function=len,
    )
    by_id = {}
    for file_hash, _name, docs in loaded:
        for i, chunk in enumerate(splitter.split_documents(docs)):
            chunk_id = hashlib.sha256(f"{file_hash}:{i}".encode()).hexdigest()
            chunk.metadata["chunk_index"] = i
            chunk.metadata["file_sha256"] = file_hash
            by_id[chunk_id] = chunk  # identical files collapse to one set of ids
    return list(by_id.keys()), list(by_id.values())


def embed_and_store_documents(
    folder_path: str, persist_dir: str, collection_name: str, embeddings=None
) -> int:
    """Index every file in folder_path. Returns the number of chunks upserted."""
    from langchain_chroma import Chroma

    if embeddings is None:
        from edge.embeddings import get_embedder

        embeddings = get_embedder()
    ids, chunks = chunk_documents(load_documents_from_folder(folder_path))
    if not chunks:
        return 0
    store = Chroma(
        persist_directory=persist_dir,
        embedding_function=embeddings,
        collection_name=collection_name,
    )
    store.add_documents(documents=chunks, ids=ids)  # upsert by id
    return len(chunks)
