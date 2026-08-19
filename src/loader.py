"""
loader.py - Smart PDF Loader for 52 Civil Engineering Files
Handles scanned (OD/OH) and text (NC) PDFs
"""
import os
import glob
from pathlib import Path
from typing import Dict, List, Tuple
from enum import Enum
from dataclasses import dataclass

import pdfplumber
from PyPDF2 import PdfReader


class PDFType(Enum):
    SCANNED_OD = "scanned_od"  # Original Définitive - scanned
    SCANNED_OH = "scanned_oH"  # Original Hors - scanned
    TEXT_NC = "text_nc"        # Note de Calcul - text PDF
    UNKNOWN = "unknown"


@dataclass
class PDFDocument:
    path: str
    filename: str
    doc_type: PDFType
    reference: str
    pages: List[Dict]
    metadata: Dict
    is_scanned: bool


class PDFClassifier:
    """Classifies PDF files based on naming convention and content"""
    
    TYPE_PATTERNS = {
        "OD": PDFType.SCANNED_OD,
        "OH": PDFType.SCANNED_OH,
        "NC": PDFType.TEXT_NC,
    }
    
    @staticmethod
    def classify_by_filename(filename: str) -> PDFType:
        """EXE-GC-OD-CO-4081-A -> SCANNED_OD
        Naming: EXE-GC-[OD/OH]-[CO/NC/FR]-...
        Index 2: OD/OH (original type)
        Index 3: CO/NC/FR (document type)
        NC = Note de Calcul = text PDF
        """
        parts = filename.upper().replace(".PDF", "").split("-")
        
        if len(parts) >= 4:
            doc_type_code = parts[3]
            if doc_type_code in PDFClassifier.TYPE_PATTERNS:
                return PDFClassifier.TYPE_PATTERNS[doc_type_code]
        
        if len(parts) >= 3:
            type_code = parts[2]
            return PDFClassifier.TYPE_PATTERNS.get(type_code, PDFType.UNKNOWN)
        
        return PDFType.UNKNOWN
    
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
    
    def _find_all_pdfs(self) -> List[str]:
        """Find all PDF files in data directory"""
        patterns = ["*.pdf", "*.PDF"]
        pdf_files = []
        for pattern in patterns:
            pdf_files.extend(glob.glob(str(self.data_dir / "**" / pattern), recursive=True))
        
        if not pdf_files:
            print(f"[LOADER] No PDFs found in {self.data_dir}")
        else:
            print(f"[LOADER] Found {len(pdf_files)} PDF files")
        
        return pdf_files
    
    def _load_single_pdf(self, pdf_path: str) -> PDFDocument:
        """Load and process a single PDF"""
        try:
            filename = os.path.basename(pdf_path)
            doc_type = self.classifier.classify_by_filename(filename)
            is_scanned = doc_type in [PDFType.SCANNED_OD, PDFType.SCANNED_OH]
            reference = self._extract_reference(filename)
            
            pages = self._extract_pages(pdf_path, is_scanned)
            
            return PDFDocument(
                path=pdf_path,
                filename=filename,
                doc_type=doc_type,
                reference=reference,
                pages=pages,
                metadata={
                    "doc_type": doc_type.value,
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
                        words = page.extract_words() or []
                    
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
        scanned = sum(1 for d in documents if d.is_scanned)
        text = len(documents) - scanned
        
        print(f"[LOADER] Summary:")
        print(f"  Total: {len(documents)} documents")
        print(f"  Scanned (OD/OH): {scanned}")
        print(f"  Text (NC): {text}")
        print(f"  Total pages: {sum(len(d.pages) for d in documents)}")
