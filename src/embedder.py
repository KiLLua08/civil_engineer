"""
embedder.py - Batch Embedding for Civil Engineering Chunks
Handles 1000+ chunks from 52 PDFs with batch_size=32
"""
from typing import List, Dict, Optional
import numpy as np
from dataclasses import dataclass

try:
    from sentence_transformers import SentenceTransformer
    SENTENCE_TRANSFORMERS_AVAILABLE = True
except ImportError:
    SENTENCE_TRANSFORMERS_AVAILABLE = False


@dataclass
class EmbeddingResult:
    chunk_id: str
    embedding: List[float]
    text: str


class TextPreprocessor:
    """Preprocess civil engineering text for embedding"""
    
    @staticmethod
    def clean_text(text: str) -> str:
        """Clean text while preserving technical terms"""
        import re
        text = re.sub(r'\s+', ' ', text)
        text = re.sub(r'[^\w\s\.\,\;\:\-\+\=\(\)\/\°\²\³]', '', text)
        return text.strip()
    
    @staticmethod
    def normalize_french(text: str) -> str:
        """Normalize French text"""
        import re
        text = text.lower()
        replacements = {'é': 'e', 'è': 'e', 'ê': 'e', 'ë': 'e',
                       'à': 'a', 'â': 'a', 'î': 'i', 'ï': 'i',
                       'ô': 'o', 'ù': 'u', 'û': 'u', 'ç': 'c'}
        for old, new in replacements.items():
            text = text.replace(old, new)
        return text


class BatchEmbedder:
    """Batch embedding for civil engineering documents"""
    
    MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
    
    def __init__(self, batch_size: int = 32):
        self.batch_size = batch_size
        self.model = None
        self.preprocessor = TextPreprocessor()
        self._load_model()
    
    def _load_model(self, skip_download: bool = True):
        """Load sentence transformer model.
        MVP: skip_download=True to avoid slow HF download on first run.
        """
        if not SENTENCE_TRANSFORMERS_AVAILABLE:
            print("[EMBEDDER] sentence-transformers not available - using dummy embeddings")
            return
        
        if skip_download:
            print("[EMBEDDER] Skipping model download (MVP mode) - using dummy embeddings")
            return
        
        try:
            print(f"[EMBEDDER] Loading model {self.MODEL_NAME}...")
            self.model = SentenceTransformer(self.MODEL_NAME)
            print("[EMBEDDER] Model loaded successfully")
        except Exception as e:
            print(f"[EMBEDDER] Error loading model: {e}")
    
    def embed_chunks(self, chunks) -> List[EmbeddingResult]:
        """Embed all chunks in batches"""
        if not self.model:
            print("[EMBEDDER] No model available, returning dummy embeddings")
            return [EmbeddingResult(
                chunk_id=c.chunk_id,
                embedding=[0.0] * 384,
                text=c.content[:100]
            ) for c in chunks]
        
        results = []
        texts = [self.preprocessor.clean_text(c.content) for c in chunks]
        chunk_ids = [c.chunk_id for c in chunks]
        
        print(f"[EMBEDDER] Embedding {len(texts)} chunks in batches of {self.batch_size}")
        
        for i in range(0, len(texts), self.batch_size):
            batch_texts = texts[i:i + self.batch_size]
            batch_ids = chunk_ids[i:i + self.batch_size]
            
            batch_embeddings = self.model.encode(batch_texts, show_progress_bar=False)
            
            for j, (chunk_id, embedding) in enumerate(zip(batch_ids, batch_embeddings)):
                results.append(EmbeddingResult(
                    chunk_id=chunk_id,
                    embedding=embedding.tolist(),
                    text=batch_texts[j][:100]
                ))
            
            print(f"  Embedded batch {i // self.batch_size + 1}/{(len(texts) + self.batch_size - 1) // self.batch_size}")
        
        print(f"[EMBEDDER] Embedded {len(results)} chunks total")
        return results
    
    def embed_query(self, query: str) -> List[float]:
        """Embed a single query"""
        if not self.model:
            return [0.0] * 384
        
        cleaned = self.preprocessor.clean_text(query)
        embedding = self.model.encode([cleaned])
        return embedding[0].tolist()
