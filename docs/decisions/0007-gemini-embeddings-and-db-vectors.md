# 0007 — Gemini embedding API instead of local PyTorch models; vectors in the run database instead of Chroma

**Date:** 2026-12-21.

**Decision.**
- Embeddings for demand-to-service fit and document retrieval come from Gemini's embedding API through the existing `edge.embeddings.get_embedder()` / `set_embedder()` seam. The model name comes from `GEMINI_EMBED_MODEL` (the owner looks up the current name in AI Studio; no default in code). Calls are batched, cached in `api_cache` and counted in the LLM budget under their own node.
- Document chunks and their embeddings are stored in the run database (`chunks` table): per run for client documents, shared for the principal's documents. Similarity is plain cosine over a few hundred vectors at most.
- Removed: `sentence-transformers`, `langchain-huggingface`, `langchain-chroma`. `chromadb` may stay installed as a CrewAI dependency but EDGE no longer imports it.

**Why.** PyTorch alone takes the backend's memory from about 207 MB to about 617 MB at import (measured on Windows), above Render's 512 MB. Chroma's files would be wiped on every Render restart; the corpora are tiny, so a vector database buys nothing.

**Costs.** A few embedding requests per run (client chunks and the two demand texts; principal chunks once per upload). Unverified: the embedding model's free-tier limits. Scores from the new embeddings differ from the old model's, so demand-fit values are not comparable with earlier runs; stored runs keep their old values.

**Alternatives rejected.** Keeping sentence-transformers (does not fit 512 MB). ONNX-only local models (still large, and another runtime to pin). pgvector (provider-specific, unnecessary at this size, and SQLite locally has no equivalent).
