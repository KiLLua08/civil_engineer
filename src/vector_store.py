"""
vector_store.py - Persistent ChromaDB Vector Store for 52 PDFs
Collection: civil_oh_52
"""
from typing import List, Dict, Optional
from pathlib import Path
import json

try:
    import chromadb
    from chromadb.config import Settings
    CHROMADB_AVAILABLE = True
except ImportError:
    CHROMADB_AVAILABLE = False


class VectorStore:
    """Persistent vector store using ChromaDB"""
    
    COLLECTION_NAME = "civil_oh_52"
    
    def __init__(self, persist_directory: str = "./chroma_db"):
        self.persist_directory = Path(persist_directory)
        self.persist_directory.mkdir(parents=True, exist_ok=True)
        self.client = None
        self.collection = None
        self._init_client()
    
    def _init_client(self):
        """Initialize ChromaDB client"""
        if not CHROMADB_AVAILABLE:
            print("[VECTORSTORE] ChromaDB not available")
            return
        
        try:
            self.client = chromadb.Client(Settings(
                chroma_db_impl="duckdb+parquet",
                persist_directory=str(self.persist_directory),
                anonymized_telemetry=False
            ))
            
            self.collection = self.client.get_or_create_collection(
                name=self.COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"}
            )
            print(f"[VECTORSTORE] Initialized with collection {self.COLLECTION_NAME}")
        except Exception as e:
            print(f"[VECTORSTORE] Error initializing: {e}")
    
    def add_embeddings(self, embeddings: List) -> bool:
        """Add embeddings to the store"""
        if not self.collection:
            print("[VECTORSTORE] No collection available")
            return False
        
        try:
            ids = [e.chunk_id for e in embeddings]
            documents = [e.text for e in embeddings]
            metadatas = [{"chunk_id": e.chunk_id} for e in embeddings]
            
            batch_size = 100
            for i in range(0, len(ids), batch_size):
                batch_ids = ids[i:i + batch_size]
                batch_docs = documents[i:i + batch_size]
                batch_metas = metadatas[i:i + batch_size]
                batch_embs = [e.embedding for e in embeddings[i:i + batch_size]]
                
                self.collection.add(
                    ids=batch_ids,
                    documents=batch_docs,
                    embeddings=batch_embs,
                    metadatas=batch_metas
                )
            
            print(f"[VECTORSTORE] Added {len(ids)} embeddings")
            return True
        except Exception as e:
            print(f"[VECTORSTORE] Error adding embeddings: {e}")
            return False
    
    def query(self, query_embedding: List[float], n_results: int = 5) -> List[Dict]:
        """Query similar documents"""
        if not self.collection:
            return []
        
        try:
            results = self.collection.query(
                query_embeddings=[query_embedding],
                n_results=n_results
            )
            
            output = []
            if results and results["ids"]:
                for i, doc_id in enumerate(results["ids"][0]):
                    output.append({
                        "id": doc_id,
                        "document": results["documents"][0][i] if results["documents"] else "",
                        "distance": results["distances"][0][i] if results["distances"] else 0
                    })
            return output
        except Exception as e:
            print(f"[VECTORSTORE] Error querying: {e}")
            return []
    
    def get_all(self) -> List[Dict]:
        """Get all stored documents"""
        if not self.collection:
            return []
        
        try:
            return self.collection.get()
        except Exception as e:
            print(f"[VECTORSTORE] Error getting all: {e}")
            return []
    
    def clear(self):
        """Clear the collection"""
        if self.collection:
            try:
                self.client.delete_collection(self.COLLECTION_NAME)
                self.collection = self.client.get_or_create_collection(
                    name=self.COLLECTION_NAME,
                    metadata={"hnsw:space": "cosine"}
                )
                print("[VECTORSTORE] Collection cleared")
            except Exception as e:
                print(f"[VECTORSTORE] Error clearing: {e}")
