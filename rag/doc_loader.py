"""Load documents, split them into chunks with deterministic ids, embed them and store
them in the run database (decision 0007), so re-indexing the same file updates chunks
instead of duplicating them. Scope: a run id for client documents, PRINCIPAL_SCOPE for
the principal's shared documents."""

import hashlib
import os

PRINCIPAL_SCOPE = "principal"


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def load_documents_from_folder(folder_path: str):
    """Return [(file_sha256, filename, [Document, ...]), ...] for PDF/TXT files."""
    # Imported here, not at module level: the tool server imports this module only for
    # PRINCIPAL_SCOPE and must stay small (Render's 512 MB).
    from langchain_community.document_loaders import PyPDFLoader, TextLoader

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
    from langchain_text_splitters import RecursiveCharacterTextSplitter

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


def build_chunks(folder_path: str, embeddings=None) -> list[dict]:
    """Chunk and embed every PDF/TXT file in folder_path, without storing anything."""
    if embeddings is None:
        from edge.embeddings import get_embedder

        embeddings = get_embedder()
    ids, chunks = chunk_documents(load_documents_from_folder(folder_path))
    if not chunks:
        return []
    vectors = embeddings.embed_documents([c.page_content for c in chunks])
    return [
        {
            "chunk_id": cid,
            "filename": c.metadata.get("source", ""),
            "chunk_index": c.metadata.get("chunk_index", 0),
            "text": c.page_content,
            "embedding": vec,
        }
        for cid, c, vec in zip(ids, chunks, vectors, strict=True)
    ]


def embed_and_store_documents(folder_path: str, scope: str, embeddings=None, repo=None) -> int:
    """Index every PDF/TXT file in folder_path under scope. Returns the number of chunks."""
    if repo is None:
        from edge.repository import get_repository

        repo = get_repository()
    chunks = build_chunks(folder_path, embeddings)
    if chunks:
        repo.save_chunks(scope, chunks)
    return len(chunks)
