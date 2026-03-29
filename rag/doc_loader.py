from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from langchain_chroma import Chroma
from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
import os
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VECTOR_DIR = os.path.join(BASE_DIR, "vector_store", "principal_company")

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

   

def load_documents_from_folder(folder_path: str):
    docs = []

    for file in os.listdir(folder_path):
        path = os.path.join(folder_path, file)

        if file.lower().endswith(".pdf"):
            docs.extend(PyPDFLoader(path).load())

        elif file.lower().endswith(".txt"):
            docs.extend(TextLoader(path, encoding='utf-8').load())

    print("Documents Loaded")
    return docs

def embed_and_store_documents(folder_path: str, persist_dir: str, collection_name: str):
    """Enhanced version with better chunking for multiple files"""
    docs = load_documents_from_folder(folder_path)
    embeddings = HuggingFaceEmbeddings(model_name=EMBED_MODEL)

    # Increase chunk size to preserve section integrity
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,      # Increased from 500
        chunk_overlap=150,    # Increased overlap to maintain context
        separators=["\n\n", "\n", ". ", " ", ""],  # Preserve paragraph structure
        length_function=len,
    )

    chunks = splitter.split_documents(docs)
    
    print(f"Loaded {len(docs)} documents, split into {len(chunks)} chunks")
    
    # Optional: Add metadata to track which file each chunk came from
    for i, chunk in enumerate(chunks):
        chunk.metadata["chunk_index"] = i
        
    Chroma.from_documents(
        documents=chunks,
        embedding=embeddings,
        persist_directory=persist_dir,
        collection_name=collection_name
    )