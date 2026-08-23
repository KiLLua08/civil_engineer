"""
loader.py - Smart PDF Loader for Civil Engineering Files
Handles scanned (OD/OH) and text (NC) PDFs
"""
import os
import glob
from pathlib import Path
from typing import Dict, List, Tuple, Optional
from enum import Enum
from dataclasses import dataclass

import pdfplumber
from PyPDF2 import PdfReader


class PDFType(Enum):
    CO = "CO"
    FR = "FR"
    NC = "NC"
    UNKNOWN = "unknown"


class Family(Enum):
    OH = "OH"
    OD = "OD"


@dataclass
class PDFDocument:
    path: str
    filename: str
    doc_type: PDFType
    family: Family
    ouvrage_id: str
    reference: str
    pages: List[Dict]
    metadata: Dict
    is_scanned: bool


class PDFClassifier:
    """
    Classifies PDF files based on naming convention.

    EXE-GC-[OH/OD]-[CO/FR/NC]-NNNN-X.pdf
    parts[2] = family (OH/OD)
    parts[3] = document type (CO/FR/NC)
    """

    VALID_DOC_TYPES = {"CO", "FR", "NC"}
    VALID_FAMILIES = {"OH", "OD"}

    @staticmethod
    def classify_by_filename(filename: str) -> Tuple[PDFType, Family, str]:
        """
        Returns (doc_type, family, ouvrage_id) or raises ValueError.
        """
        import os
        clean = os.path.basename(filename).upper()
        if clean.endswith(".PDF"):
            clean = clean[:-4]

        parts = clean.split("-")
        if len(parts) < 5:
            raise ValueError(f"Filename too short: {filename}")

        family_str = parts[2]
        doc_type_str = parts[3]
        ouvrage_number = parts[4]

        if family_str not in PDFClassifier.VALID_FAMILIES:
            raise ValueError(f"Invalid family '{family_str}' in {filename}")
        if doc_type_str not in PDFClassifier.VALID_DOC_TYPES:
            raise ValueError(f"Invalid doc_type '{doc_type_str}' in {filename}")

        family = Family(family_str)
        doc_type = PDFType(doc_type_str)
        ouvrage_id = f"{family_str}-{ouvrage_number}"

        return doc_type, family, ouvrage_id

    @staticmethod
    def classify_by_content(pdf_path: str) -> bool:
        """Check if PDF is scanned (image-based) or text-based"""
        try:
            with pdfplumber.open(pdf_path) as pdf:
                first_page = pdf.pages[0]
                text = first_page.extract_text() or ""
                words = first_page.extract_words() or []
                return len(words) < 10 and len(text) < 50
        except Exception:
            return True


class PDFOCRExtractor:
    """Extract text from scanned PDFs using OCR"""
    
    def __init__(self):
        self.ocr_available = False
        try:
            import pytesseract
            self.ocr_available = True
        except ImportError:
            pass
    
    def extract_from_image(self, image) -> str:
        if not self.ocr_available:
            return ""
        try:
            import pytesseract
            return pytesseract.image_to_string(image, lang="fra")
        except Exception:
            return ""


class PDFLoader:
    """Main loader for 52 civil engineering PDFs"""
    
    def __init__(self, data_dir: str = "./data"):
        self.data_dir = Path(data_dir)
        self.classifier = PDFClassifier()
        self.ocr_extractor = PDFOCRExtractor()
    
    def load_all_pdfs(self) -> List[PDFDocument]:
        """Load all 52 PDFs from data directory"""
        pdf_files = self._find_all_pdfs()
        documents = []

        for pdf_path in sorted(pdf_files):
            doc = self._load_single_pdf(pdf_path)
            if doc:
                documents.append(doc)

        print(f"[LOADER] Loaded {len(documents)} documents")
        self._print_summary(documents)
        return documents

    def load_single_pdf(self, pdf_path: str) -> Optional[PDFDocument]:
        """Load one PDF by path (classification + page extraction only)."""
        return self._load_single_pdf(pdf_path)
    
    def _find_all_pdfs(self) -> List[str]:
        """Find all PDF files, deduplicate by resolved absolute path."""
        seen = {}
        for pattern in ["*.pdf", "*.PDF"]:
            for path_str in glob.glob(str(self.data_dir / "**" / pattern), recursive=True):
                resolved = str(Path(path_str).resolve())
                if resolved not in seen:
                    seen[resolved] = path_str

        pdf_files = sorted(seen.values())

        if not pdf_files:
            print(f"[LOADER] No PDFs found in {self.data_dir}")
        else:
            print(f"[LOADER] Found {len(pdf_files)} PDF files")

        return pdf_files
    
    def _load_single_pdf(self, pdf_path: str) -> Optional[PDFDocument]:
        """Load and process a single PDF"""
        try:
            filename = os.path.basename(pdf_path)
            doc_type, family, ouvrage_id = PDFClassifier.classify_by_filename(filename)
            is_scanned = doc_type in [PDFType.CO, PDFType.FR]
            reference = f"{family.value}-{doc_type.value}-{ouvrage_id}"
            
            pages = self._extract_pages(pdf_path, is_scanned)
            
            return PDFDocument(
                path=pdf_path,
                filename=filename,
                doc_type=doc_type,
                family=family,
                ouvrage_id=ouvrage_id,
                reference=reference,
                pages=pages,
                metadata={
                    "doc_type": doc_type.value,
                    "family": family.value,
                    "ouvrage_id": ouvrage_id,
                    "is_scanned": is_scanned,
                    "reference": reference,
                    "num_pages": len(pages)
                },
                is_scanned=is_scanned
            )
        except Exception as e:
            print(f"[LOADER] Error loading {pdf_path}: {e}")
            return None
    
    def _extract_pages(self, pdf_path: str, is_scanned: bool) -> List[Dict]:
        """Extract text content from all pages"""
        pages = []
        
        try:
            with pdfplumber.open(pdf_path) as pdf:
                for i, page in enumerate(pdf.pages):
                    text = ""
                    words = []
                    
                    if not is_scanned:
                        text = page.extract_text() or ""
                    
                    if not text and is_scanned:
                        try:
                            import pytesseract
                            img = page.to_image(resolution=300)
                            text = pytesseract.image_to_string(img.original, lang="fra")
                        except Exception:
                            text = f"[SCANNED PAGE {i+1}]"
                    
                    pages.append({
                        "page_num": i + 1,
                        "text": text,
                        "words": words,
                        "width": float(page.width),
                        "height": float(page.height),
                        "is_scanned": is_scanned
                    })
        except Exception as e:
            print(f"[LOADER] Error extracting pages from {pdf_path}: {e}")
        
        return pages
    
    def _extract_reference(self, filename: str) -> str:
        """Extract reference code from filename"""
        parts = filename.upper().replace(".PDF", "").split("-")
        if len(parts) >= 4:
            return "-".join(parts[:4])
        return filename.replace(".pdf", "").replace(".PDF", "")
    
    def _print_summary(self, documents: List[PDFDocument]):
        """Print summary of loaded documents"""
        from collections import Counter
        type_counts = Counter(d.doc_type.value for d in documents)
        family_counts = Counter(d.family.value for d in documents)
        
        print(f"[LOADER] Summary:")
        print(f"  Total: {len(documents)} documents")
        print(f"  By type: {dict(type_counts)}")
        print(f"  By family: {dict(family_counts)}")
        print(f"  Total pages: {sum(len(d.pages) for d in documents)}")
