"""Shared offline fakes."""

import numpy as np


class KeywordEmbeddings:
    """Deterministic fake embedder: one axis per keyword; text containing a
    keyword gets weight on that axis. Same interface as LangChain Embeddings."""

    KEYWORDS = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta"]

    def _vec(self, text):
        v = np.zeros(384)
        t = str(text).lower()
        for i, k in enumerate(self.KEYWORDS):
            if k in t:
                v[i] = 1.0
        if not v.any():
            v[383] = 1.0
        return v.tolist()

    def embed_query(self, text):
        return self._vec(text)

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]
