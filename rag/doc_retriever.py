from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from langchain_community.vectorstores import Chroma
from langchain_chroma import Chroma
import os
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VECTOR_DIR = os.path.join(BASE_DIR, "vector_store", "principal_company")
CLIENT_VECTOR_DIR = os.path.join(BASE_DIR, "vector_store", "target_client")
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
embeddings = HuggingFaceEmbeddings(model_name=EMBED_MODEL)

def retrieve_context(query: str, k: int = 5):
        
    db = Chroma(
            persist_directory=VECTOR_DIR,
            embedding_function=embeddings,
            collection_name="principal_company_docs"
        )

    
    docs = db.similarity_search(query, k=k)
    return [d.page_content for d in docs]

def retrieve_client_context(query: str, k: int = 5):
    db = Chroma(
        persist_directory=CLIENT_VECTOR_DIR,
        embedding_function=embeddings,
        collection_name="target_client_docs"
    )

    docs = db.similarity_search(query, k=k)
    return [d.page_content for d in docs]