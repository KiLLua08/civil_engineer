"""
chunker.py - Structured Chunker for Civil Engineering Documents
Preserves page, section, and document metadata for traceability
"""
from typing import List, Dict, Optional
from dataclasses import dataclass, field
import re


@dataclass
class Chunk:
    content: str
    chunk_id: str
    document: str
    reference: str
    page_num: int
    section: str
    subsection: str
    metadata: Dict = field(default_factory=dict)


class SectionDetector:
    """Detect sections in French civil engineering documents"""
    
    SECTION_PATTERNS = [
        r"(?:SECTION|Section)\s*[:\.]?\s*(\d+[\.\d]*)\s*[:\-\s]*(.+?)(?:\n|$)",
        r"(\d+[\.\d]+)\s+([A-Z][a-zéèêëïîôùûçà]+(?:\s+[A-Z][a-zéèêëïîôùûçà]+)*)",
        r"(CHAPITRE|Chapitre|CHAP)\s*(\d+)\s*[:\-\s]*(.+?)(?:\n|$)",
    ]
    
    SUBSECTION_KEYWORDS = [
        "calcule", "calcul", "dimensionnement", "vérification",
        "ferraillage", "coffrage", "dosage", "armatures",
        "dalot", "puits", "radier", "voile", "piedroit",
        "semelle", "dalle", "poutre", "structure"
    ]
    
    @staticmethod
    def detect_sections(text: str) -> List[Dict]:
        """Detect sections from text content"""
        sections = []
        
        for pattern in SectionDetector.SECTION_PATTERNS:
            matches = re.finditer(pattern, text, re.MULTILINE)
            for match in matches:
                sections.append({
                    "number": match.group(1) if match.lastindex >= 1 else "",
                    "title": match.group(2) if match.lastindex >= 2 else "",
                    "start": match.start(),
                    "end": match.end()
                })
        
        sections.sort(key=lambda x: x["start"])
        return sections
    
    @staticmethod
    def detect_subsections(text: str) -> List[str]:
        """Detect subsections by keywords"""
        found = []
        text_lower = text.lower()
        for keyword in SectionDetector.SUBSECTION_KEYWORDS:
            if keyword in text_lower:
                found.append(keyword)
        return found


class ChunkStrategy:
    """Chunking strategies for different document types"""
    
    @staticmethod
    def chunk_by_page(doc: Dict, max_chunk_size: int = 2000) -> List[Chunk]:
        """Page-based chunking for scanned documents"""
        chunks = []
        
        for page in doc.get("pages", []):
            text = page.get("text", "")
            if not text or len(text.strip()) < 10:
                continue
            
            page_num = page.get("page_num", 1)
            sections = SectionDetector.detect_sections(text)
            subsections = SectionDetector.detect_subsections(text)
            
            if len(text) <= max_chunk_size:
                chunk = Chunk(
                    content=text,
                    chunk_id=f"{doc['reference']}_P{page_num}",
                    document=doc["filename"],
                    reference=doc["reference"],
                    page_num=page_num,
                    section=sections[0]["title"] if sections else "General",
                    subsection=", ".join(subsections) if subsections else "",
                    metadata={
                        "doc_type": doc.get("doc_type", ""),
                        "page_width": page.get("width", 0),
                        "page_height": page.get("height", 0),
                        "is_scanned": page.get("is_scanned", False),
                        "sections": [s["title"] for s in sections]
                    }
                )
                chunks.append(chunk)
            else:
                paragraphs = text.split("\n\n")
                current_chunk = ""
                
                for para in paragraphs:
                    if len(current_chunk) + len(para) < max_chunk_size:
                        current_chunk += para + "\n\n"
                    else:
                        if current_chunk.strip():
                            chunk = Chunk(
                                content=current_chunk.strip(),
                                chunk_id=f"{doc['reference']}_P{page_num}_C{len(chunks)+1}",
                                document=doc["filename"],
                                reference=doc["reference"],
                                page_num=page_num,
                                section=sections[0]["title"] if sections else "General",
                                subsection=", ".join(subsections) if subsections else "",
                                metadata={"doc_type": doc.get("doc_type", "")}
                            )
                            chunks.append(chunk)
                        current_chunk = para + "\n\n"
                
                if current_chunk.strip():
                    chunk = Chunk(
                        content=current_chunk.strip(),
                        chunk_id=f"{doc['reference']}_P{page_num}_C{len(chunks)+1}",
                        document=doc["filename"],
                        reference=doc["reference"],
                        page_num=page_num,
                        section=sections[0]["title"] if sections else "General",
                        subsection=", ".join(subsections) if subsections else "",
                        metadata={"doc_type": doc.get("doc_type", "")}
                    )
                    chunks.append(chunk)
        
        return chunks
    
    @staticmethod
    def chunk_by_section(doc: Dict) -> List[Chunk]:
        """Section-based chunking for text documents (NC)"""
        chunks = []
        
        for page in doc.get("pages", []):
            text = page.get("text", "")
            if not text or len(text.strip()) < 10:
                continue
            
            page_num = page.get("page_num", 1)
            sections = SectionDetector.detect_sections(text)
            
            if not sections:
                chunk = Chunk(
                    content=text,
                    chunk_id=f"{doc['reference']}_P{page_num}",
                    document=doc["filename"],
                    reference=doc["reference"],
                    page_num=page_num,
                    section="General",
                    subsection="",
                    metadata={"doc_type": doc.get("doc_type", "")}
                )
                chunks.append(chunk)
            else:
                for i, section in enumerate(sections):
                    start = section["start"]
                    end = sections[i + 1]["start"] if i + 1 < len(sections) else len(text)
                    section_text = text[start:end].strip()
                    
                    if section_text:
                        subsections = SectionDetector.detect_subsections(section_text)
                        chunk = Chunk(
                            content=section_text,
                            chunk_id=f"{doc['reference']}_P{page_num}_S{i+1}",
                            document=doc["filename"],
                            reference=doc["reference"],
                            page_num=page_num,
                            section=section.get("title", f"Section {i+1}"),
                            subsection=", ".join(subsections),
                            metadata={
                                "doc_type": doc.get("doc_type", ""),
                                "section_number": section.get("number", "")
                            }
                        )
                        chunks.append(chunk)
        
        return chunks


class DocumentChunker:
    """Main chunker for civil engineering documents"""
    
    def __init__(self, max_chunk_size: int = 2000):
        self.max_chunk_size = max_chunk_size
        self.strategy = ChunkStrategy()
    
    def chunk_documents(self, documents: List[Dict]) -> List[Chunk]:
        """Chunk all documents"""
        all_chunks = []
        
        for doc in documents:
            is_scanned = doc.get("is_scanned", False)
            
            if is_scanned:
                chunks = self.strategy.chunk_by_page(doc, self.max_chunk_size)
            else:
                chunks = self.strategy.chunk_by_section(doc)
            
            all_chunks.extend(chunks)
        
        print(f"[CHUNKER] Created {len(all_chunks)} chunks from {len(documents)} documents")
        return all_chunks
    
    def get_chunks_by_reference(self, chunks: List[Chunk], reference: str) -> List[Chunk]:
        """Get chunks for a specific document reference"""
        return [c for c in chunks if c.reference == reference]
    
    def get_chunks_by_section(self, chunks: List[Chunk], section: str) -> List[Chunk]:
        """Get chunks for a specific section"""
        return [c for c in chunks if section.lower() in c.section.lower()]
    
    def get_ferraillage_chunks(self, chunks: List[Chunk]) -> List[Chunk]:
        """Get chunks related to ferraillage (reinforcement)"""
        keywords = ["ferraillage", "armature", "fer", "acier", "barre", "maille"]
        return [
            c for c in chunks
            if any(kw in c.content.lower() or kw in c.section.lower() for kw in keywords)
        ]
    
    def get_coffrage_chunks(self, chunks: List[Chunk]) -> List[Chunk]:
        """Get chunks related to coffrage (formwork)"""
        keywords = ["coffrage", "plan", "cote", "dimension", "épaisseur"]
        return [
            c for c in chunks
            if any(kw in c.content.lower() or kw in c.section.lower() for kw in keywords)
        ]
