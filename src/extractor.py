"""
extractor.py - Extraction pipeline for CO, NC, and FR documents.

Extracts geometry, materials, calculations, and reinforcement from PDFs.
Preserves source text and page references. Never invents values.
"""
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .schema import (
    ProjectData, Geometry, Materials, Calculations, Reinforcement,
    ReinforcementBar, ReinforcementZone, ExtractedDocument, BarDimension
)


class TextExtractor:
    """Base text extraction with source tracking."""

    @staticmethod
    def extract_value(text: str, patterns: List[str], default=None, page_num: int = 0) -> Tuple[Optional[str], Optional[int], Optional[str]]:
        """Extract a value using regex patterns.
        Returns (value, source_page, source_text) or (default, None, None).
        """
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                value = match.group(1) if match.lastindex >= 1 else match.group(0)
                context_start = max(0, match.start() - 50)
                context_end = min(len(text), match.end() + 50)
                context = text[context_start:context_end].strip()
                return value, page_num, context
        return default, None, None

    @staticmethod
    def extract_numeric(text: str, patterns: List[str], default=None, page_num: int = 0) -> Tuple[Optional[float], Optional[int], Optional[str]]:
        """Extract numeric value. Handles French comma decimals."""
        val, page, ctx = TextExtractor.extract_value(text, patterns, None, page_num)
        if val is not None:
            try:
                val = float(val.replace(",", "."))
                return val, page, ctx
            except (ValueError, TypeError):
                pass
        return default, page, ctx


class COExtractor:
    """Extract geometry and structural information from Plan de Coffrage."""

    GEOMETRY_PATTERNS = [
        r"hauteur\s*:\s*h\s*\(m\)\s*=\s*([\d,\.]+)",
        r"largeur\s*:\s*l\s*\(m\)\s*=\s*([\d,\.]+)",
        r"epaisseur\s*:\s*e\s*\(m\)\s*=\s*([\d,\.]+)",
        r"hauteur\s*[:=]\s*([\d,\.]+)\s*(?:m|cm)?",
        r"largeur\s*[:=]\s*([\d,\.]+)\s*(?:m|cm)?",
    ]

    DESCRIPTION_PATTERNS = [
        r"(?:dalot|puits|radier|voile|piedroit|semelle|dalle|poutre)",
        r"(?:1\s*[xX×]\s*1|1\.5\s*[xX×]\s*1\.5|2\s*[xX×]\s*2)",
    ]

    def extract(self, doc_data: Dict) -> ExtractedDocument:
        """Extract information from CO document."""
        pages = doc_data.get("pages", [])

        extracted = ExtractedDocument(
            filename=doc_data.get("filename"),
            path=doc_data.get("path"),
            doc_type="CO",
            pages_total=len(pages),
            pages_with_text=sum(1 for p in pages if p.get("text", "").strip()),
            is_scanned=doc_data.get("is_scanned", True),
        )

        return extracted

    def extract_geometry(self, doc_data: Dict) -> Geometry:
        """Extract geometry from CO pages."""
        pages = doc_data.get("pages", [])
        geometry = Geometry()

        for page in pages:
            text = page.get("text", "")
            page_num = page.get("page_num", 0)

            if not text or text.startswith("[SCANNED PAGE"):
                continue

            patterns_map = [
                (r"largeur\s*:\s*l\s*\(m\)\s*=\s*([\d,\.]+)", "largeur"),
                (r"hauteur\s*:\s*h\s*\(m\)\s*=\s*([\d,\.]+)", "hauteur"),
                (r"epaisseur\s*:\s*e\s*\(m\)\s*=\s*([\d,\.]+)", "epaisseur"),
            ]

            for pattern, field_name in patterns_map:
                val, pg, ctx = TextExtractor.extract_numeric(
                    text, [pattern], page_num=page_num
                )
                if val is not None and getattr(geometry, field_name) is None:
                    setattr(geometry, field_name, val)
                    if geometry.source_page is None:
                        geometry.source_page = pg
                        geometry.source_text = ctx

        return geometry


class NCExtractor:
    """Extract engineering parameters from Note de Calcul."""

    MATERIAL_PATTERNS = {
        "fc28": [
            r"fc28?\s*[:=]\s*([\d,\.]+)\s*(?:MPa|mpa)?",
            r"f\s*=\s*([\d,\.]+)\s*MPa",
            r"classe\s+(?:de\s+)?[bB]eton\s*[:=]?\s*C(\d+)",
        ],
        "fe": [
            r"fe\s*[:=]\s*([\d,\.]+)\s*(?:MPa|mpa)?",
            r"([\d,\.]+)\s*[Mm][Pp]a\s*\(aciers?\s+HA\)",
            r"acier\s*[:=]?\s*(?:HA|B)\s*([\d,\.]+)",
        ],
        "enrobage": [
            r"[Ee]nrobage\s*[:=]\s*([\d,\.]+)\s*(?:cm)?",
            r"[Ee]nrob\.?\s*[:=]\s*([\d,\.]+)",
        ],
    }

    CALCULATION_PATTERNS = {
        "tau_max": [r"tau[_\.]?max\s*[:=]\s*([\d,\.]+)"],
        "tau_lim": [r"tau[_\.]?lim\s*[:=]\s*([\d,\.]+)"],
        "qmax": [r"Qmax\s*[:=]\s*([\d,\.]+)\s*(?:kN|kN)?"],
        "as_min": [r"As[,\.]?min\s*[:=]\s*([\d,\.]+)"],
        "as_max": [r"As[,\.]?max\s*[:=]\s*([\d,\.]+)"],
        "mu": [r"mu\s*[:=]\s*([\d,\.]+)"],
    }

    GEOMETRY_PATTERNS = {
        "hauteur": [
            r"hauteur\s*:\s*h\s*\(m\)\s*=\s*([\d,\.]+)",
            r"hauteur\s*[:=]\s*([\d,\.]+)\s*m",
        ],
        "largeur": [
            r"largeur\s*:\s*l\s*\(m\)\s*=\s*([\d,\.]+)",
            r"largeur\s*[:=]\s*([\d,\.]+)\s*m",
        ],
        "epaisseur": [
            r"epaisseur\s*:\s*e\s*\(m\)\s*=\s*([\d,\.]+)",
            r"epaisseur\s*[:=]\s*([\d,\.]+)\s*m",
            r"e\s*\(m\)\s*=\s*([\d,\.]+)",
        ],
    }

    def extract(self, doc_data: Dict) -> ExtractedDocument:
        """Extract document metadata from NC."""
        pages = doc_data.get("pages", [])

        return ExtractedDocument(
            filename=doc_data.get("filename"),
            path=doc_data.get("path"),
            doc_type="NC",
            pages_total=len(pages),
            pages_with_text=sum(1 for p in pages if p.get("text", "").strip()),
            is_scanned=doc_data.get("is_scanned", False),
        )

    def _parse_french_float(self, val: str) -> Optional[float]:
        """Parse French decimal format (comma as decimal separator)."""
        if val is None:
            return None
        try:
            return float(val.replace(",", "."))
        except (ValueError, TypeError):
            return None

    def extract_materials(self, doc_data: Dict) -> Materials:
        """Extract material properties from NC pages."""
        pages = doc_data.get("pages", [])
        materials = Materials()

        for page in pages:
            text = page.get("text", "")
            page_num = page.get("page_num", 0)

            if not text:
                continue

            for field_name, patterns in self.MATERIAL_PATTERNS.items():
                val, pg, ctx = TextExtractor.extract_value(
                    text, patterns, page_num=page_num
                )
                if val is not None and getattr(materials, field_name) is None:
                    parsed = self._parse_french_float(val)
                    if parsed is not None:
                        setattr(materials, field_name, parsed)
                        if materials.source_page is None:
                            materials.source_page = pg
                            materials.source_text = ctx

        return materials

    def extract_geometry_from_nc(self, doc_data: Dict) -> Geometry:
        """Extract geometry from NC pages (often more reliable than CO)."""
        pages = doc_data.get("pages", [])
        geometry = Geometry()

        for page in pages:
            text = page.get("text", "")
            page_num = page.get("page_num", 0)

            if not text:
                continue

            for field_name, patterns in self.GEOMETRY_PATTERNS.items():
                val, pg, ctx = TextExtractor.extract_numeric(
                    text, patterns, page_num=page_num
                )
                if val is not None and getattr(geometry, field_name) is None:
                    setattr(geometry, field_name, val)
                    if geometry.source_page is None:
                        geometry.source_page = pg
                        geometry.source_text = ctx

        return geometry

    def extract_calculations(self, doc_data: Dict) -> Calculations:
        """Extract calculation parameters from NC pages."""
        pages = doc_data.get("pages", [])
        calcs = Calculations()

        for page in pages:
            text = page.get("text", "")
            page_num = page.get("page_num", 0)

            if not text:
                continue

            for field_name, patterns in self.CALCULATION_PATTERNS.items():
                val, pg, ctx = TextExtractor.extract_numeric(
                    text, patterns, page_num=page_num
                )
                if val is not None and getattr(calcs, field_name) is None:
                    setattr(calcs, field_name, val)
                    if calcs.source_page is None:
                        calcs.source_page = pg
                        calcs.source_text = ctx

        return calcs


class FRExtractor:
    """Extract structured reinforcement from Plan de Ferraillage (reference/ground truth)."""

    REBAR_PATTERNS = [
        r"HA\s*(\d+)\s*(?:e\s*=\s*(\d+))?",
        r"(?:barre|armature)\s*(\d+)\s*(?:mm|Φ)",
    ]

    MARK_PATTERNS = [
        r"([A-Z]\d+[-/]\d+)",
        r"repere\s*[:=]\s*(\S+)",
    ]

    def extract(self, doc_data: Dict) -> ExtractedDocument:
        """Extract document metadata from FR."""
        pages = doc_data.get("pages", [])

        return ExtractedDocument(
            filename=doc_data.get("filename"),
            path=doc_data.get("path"),
            doc_type="FR",
            pages_total=len(pages),
            pages_with_text=sum(1 for p in pages if p.get("text", "").strip()),
            is_scanned=doc_data.get("is_scanned", True),
        )

    def extract_reinforcement(self, doc_data: Dict) -> Reinforcement:
        """Extract reinforcement information from FR pages."""
        pages = doc_data.get("pages", [])
        reinforcement = Reinforcement()

        all_text = []
        source_pages = []

        for page in pages:
            text = page.get("text", "")
            page_num = page.get("page_num", 0)

            if not text or text.startswith("[SCANNED PAGE"):
                continue

            all_text.append(text)
            source_pages.append(page_num)

            for match in re.finditer(r"HA\s*(\d+)\s*(?:e\s*=\s*(\d+))?", text, re.IGNORECASE):
                diameter = int(match.group(1))
                spacing = int(match.group(2)) if match.group(2) else None

                bar = ReinforcementBar(
                    diameter=diameter,
                    spacing=spacing,
                    source_page=page_num,
                    source_text=match.group(0),
                )
                reinforcement.bars.append(bar)

            for match in re.finditer(r"([A-Z]\d+[-/]\d+)", text):
                mark = match.group(1)
                existing = next((b for b in reinforcement.bars if b.mark == mark), None)
                if existing is None:
                    bar = ReinforcementBar(
                        mark=mark,
                        source_page=page_num,
                        source_text=match.group(0),
                    )
                    reinforcement.bars.append(bar)

        reinforcement.raw_text = "\n\n".join(all_text) if all_text else None
        reinforcement.source_pages = source_pages

        return reinforcement


class ProjectExtractor:
    """Orchestrate extraction for an entire project."""

    def __init__(self):
        self.co_extractor = COExtractor()
        self.nc_extractor = NCExtractor()
        self.fr_extractor = FRExtractor()

    def extract_project(self, project_id: str, project_record: Dict) -> ProjectData:
        """Extract all available information from a project."""
        project = ProjectData(
            project_id=project_id,
            family=project_record.get("family"),
            status=project_record.get("status"),
            co_file=project_record.get("co_file"),
            nc_file=project_record.get("nc_file"),
            fr_file=project_record.get("fr_file"),
        )

        missing = []

        if project_record.get("co_path"):
            co_doc = self._load_doc(project_record["co_path"])
            if co_doc:
                project.co_extracted = self.co_extractor.extract(co_doc)
                project.geometry = self.co_extractor.extract_geometry(co_doc)
            else:
                missing.append("co_document_load_failed")
        else:
            missing.append("co_file")

        if project_record.get("nc_path"):
            nc_doc = self._load_doc(project_record["nc_path"])
            if nc_doc:
                project.nc_extracted = self.nc_extractor.extract(nc_doc)
                project.materials = self.nc_extractor.extract_materials(nc_doc)
                project.calculations = self.nc_extractor.extract_calculations(nc_doc)
                nc_geometry = self.nc_extractor.extract_geometry_from_nc(nc_doc)
                if not project.geometry.largeur and nc_geometry.largeur:
                    project.geometry.largeur = nc_geometry.largeur
                if not project.geometry.hauteur and nc_geometry.hauteur:
                    project.geometry.hauteur = nc_geometry.hauteur
                if not project.geometry.epaisseur and nc_geometry.epaisseur:
                    project.geometry.epaisseur = nc_geometry.epaisseur
            else:
                missing.append("nc_document_load_failed")
        else:
            missing.append("nc_file")

        if project_record.get("fr_path"):
            fr_doc = self._load_doc(project_record["fr_path"])
            if fr_doc:
                project.fr_extracted = self.fr_extractor.extract(fr_doc)
                project.reinforcement = self.fr_extractor.extract_reinforcement(fr_doc)
            else:
                missing.append("fr_document_load_failed")
        else:
            missing.append("fr_file")

        if not project.geometry.largeur:
            missing.append("geometry.largeur")
        if not project.geometry.hauteur:
            missing.append("geometry.hauteur")
        if not project.geometry.epaisseur:
            missing.append("geometry.epaisseur")
        if not project.materials.fc28:
            missing.append("materials.fc28")
        if not project.materials.fe:
            missing.append("materials.fe")
        if not project.materials.enrobage:
            missing.append("materials.enrobage")
        if not project.reinforcement.bars:
            missing.append("reinforcement.bars")

        project.missing_fields = missing

        return project

    def _load_doc(self, pdf_path: str) -> Optional[Dict]:
        """Load a single PDF and return as dict."""
        from .loader import PDFLoader
        import os

        loader = PDFLoader(str(Path(pdf_path).parent))
        filename = os.path.basename(pdf_path)

        for doc in loader.load_all_pdfs():
            if doc.filename == filename:
                return {
                    "path": doc.path,
                    "filename": doc.filename,
                    "doc_type": doc.doc_type,
                    "family": doc.family,
                    "ouvrage_id": doc.ouvrage_id,
                    "reference": doc.reference,
                    "pages": doc.pages,
                    "metadata": doc.metadata,
                    "is_scanned": doc.is_scanned,
                }
        return None
