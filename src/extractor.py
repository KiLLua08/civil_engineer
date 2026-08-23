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
    ReinforcementBar, ReinforcementZone, ExtractedDocument, BarDimension,
    SectionRequirement
)
from .textnorm import normalize_symbol_font

# Gravity used to convert tonne-force to kilonewtons (NC values are given
# in t/ml). Standard value g = 9.81 m/s2.
G_STANDARD = 9.81


class TextExtractor:
    """Base text extraction with source tracking."""

    @staticmethod
    def extract_value(text: str, patterns: List[str], default=None, page_num: int = 0,
                      flags: int = re.IGNORECASE | re.MULTILINE) -> Tuple[Optional[str], Optional[int], Optional[str]]:
        """Extract a value using regex patterns.
        Returns (value, source_page, source_text) or (default, None, None).
        """
        for pattern in patterns:
            match = re.search(pattern, text, flags)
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
            r"fc\s*28\s*\(\s*[Mm][Pp]a\s*\)\s*[:=]\s*([\d,\.]+)",
            r"fc\s*28?\s*[:=]\s*([\d,\.]+)",
            r"f\s*c\s*28\s*=\s*([\d,\.]+)",
            r"classe\s+(?:de\s+)?[bB]eton\s*[:=]?\s*C(\d+)",
        ],
        "fe": [
            r"f\s*e\s*[:=]\s*([\d,\.]+)\s*Mpa",
            r"fe\s*[:=]\s*([\d,\.]+)\s*Mpa",
            # NOTE: the former fallback `([\d,\.]+) Mpa (aciers HA)` was removed
            # deliberately: it matched the SLS admissible steel stress line
            # "σs = 250,0 Mpa (aciers HA)" and confused the serviceability
            # stress limit with the steel yield strength Fe. If a NC states no
            # explicit fe, extraction must stop honestly instead of guessing.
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

    # ------------------------------------------------------------------
    # Phase 1 engineering fields - each value keeps its own provenance.
    # Patterns operate on NORMALIZED text (see textnorm.normalize_symbol_font).
    # ------------------------------------------------------------------
    ENGINEERING_PATTERNS = {
        # "τ u max = 0,94 Mpa"   (Symbol glyphs \uf074 \uf03d normalized)
        "tau_u_max_mpa": [
            r"[τt]\s*u\s*max\s*[:=]\s*([\d,\.]+)\s*Mpa",
        ],
        # OH1.1 p.8: "La section d'acier minimale A = 1,97\ns,min"
        # (subscript wraps to next line -> anchor on the wording, not "As,min")
        "as_min_nc_cm2_m": [
            r"acier\s+minimale\s+A\s*[:=]\s*([\d,\.]+)",
            r"As\s*,?\s*min\s*[:=]\s*([\d,\.]+)",
        ],
    }

    # τlim appears inside a full sentence:
    # "...sans reprise de bétonnage sur leurs épaisseur et 1,17 Mpa"
    # Requires DOTALL (sentence may span wrapped lines).
    TAU_LIM_SENTENCE_PATTERN = (
        r"reprise de b[ée]tonnage.{0,300}?([\d,\.]+)\s*Mpa"
    )

    # "Qmax (t/ml) = 19,16" - unit captured explicitly so that conversion
    # decisions are data-driven instead of assumed.
    QMAX_PATTERN = re.compile(
        r"Qmax\s*(?:\(\s*(?P<unit>t\s*/?\s*ml|k\s*[nN]\s*/?\s*m[l]?)\s*\))?\s*[:=]\s*(?P<val>[\d,\.]+)",
        re.IGNORECASE,
    )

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
            text = normalize_symbol_font(page.get("text", ""))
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

    # Pattern for NC "Ferraillage principal" table rows:
    #   "Section (A) 4,42 Supérieure HA12 20cm"
    #   "Traverse Section (I) 6,80 Inférieure HA10+HA10 renfort 20cm"
    # NOTE: no lazy quantified character classes here — this Python build
    # mis-evaluates `X[class]*?Y?` constructs (verified: CPython 3.13.7).
    FERRAILAGE_ROW_PATTERN = re.compile(
        r"(?:(?P<part>Traverse|Radier|Pi[ée]droits?)\s+)?"
        r"Section\s*\((?P<section>[A-Z])\)\s+"
        r"(?P<area>[\d,\.]+)\s+"
        r"(?:(?P<nappe>Sup[ée]rieure|Inf[ée]rieure|Int[ée]rieure|Ext[ée]rieure)\s+)?"
        r"(?P<ferraillage>HA\s*\d+(?:\s*\+\s*HA\s*\d+)*)\s*"
        r"(?:renfort)?\s*"
        r"(?:e\s*[:=]\s*)?(?P<spacing>\d+(?:[,.]\d+)?)\s*(?P<spacing_unit>cm|mm)",
        re.IGNORECASE,
    )

    def extract_reinforcement_table(self, doc_data: Dict) -> List[Dict]:
        """
        Parse the NC 'Ferraillage principal' table into structured zones.

        Each row yields: section label, area, position, diameters,
        spacing, part (traverse/radier/piedroit), raw text.
        Only rows actually present in the NC text are returned.
        """
        pages = doc_data.get("pages", [])
        zones = []

        for page in pages:
            text = normalize_symbol_font(page.get("text", ""))
            page_num = page.get("page_num", 0)
            if not text:
                continue

            for match in self.FERRAILAGE_ROW_PATTERN.finditer(text):
                ferraillage_raw = match.group("ferraillage") or ""
                diameters = [
                    int(d) for d in re.findall(r"HA\s*(\d+)", ferraillage_raw, re.IGNORECASE)
                ]
                if not diameters:
                    continue

                spacing_val = self._parse_french_float(match.group("spacing"))
                spacing_unit = (match.group("spacing_unit") or "cm").lower()
                if spacing_val is not None:
                    if spacing_unit == "mm":
                        spacing_m = spacing_val / 1000.0
                    else:  # cm
                        spacing_m = spacing_val / 100.0
                else:
                    spacing_m = None

                zones.append({
                    "part": (match.group("part") or "").lower() or None,
                    "section": match.group("section"),
                    "as_required_cm2_m": self._parse_french_float(match.group("area")),
                    "position": (match.group("nappe") or "").lower() or None,
                    "diameters_mm": sorted(set(diameters)),
                    "diameter_mm": max(diameters),
                    "spacing_m": spacing_m,
                    "ferraillage_text": ferraillage_raw.strip(),
                    "source_page": page_num,
                    "source_text": match.group(0).strip(),
                })

        return self._infer_missing_parts(zones)

    @staticmethod
    def _infer_missing_parts(zones: List[Dict]) -> List[Dict]:
        """
        Fill a missing 'part' using PDF merged-cell continuation semantics.

        In the NC table, the element label (Traverse/Radier/Piedroits)
        spans several rows as a merged cell; pdfplumber linearizes it onto
        ONE row of the group, leaving continuation rows unlabeled.

        Deterministic rules (no invention - structural inference):
          - labeled row            -> keep its own part;
          - unlabeled WITH nappe   -> continuation of the PREVIOUS labeled
                                      group (fallback: next labeled);
          - unlabeled WITHOUT nappe-> belongs to the group announced by the
                                      NEXT labeled row (walls often repeat
                                      section letters; their merged label
                                      may sit mid-group). Fallback: previous.
        Rows remaining unlabeled are left as-is (honest unknowns).
        """
        n = len(zones)

        def prev_labeled(i):
            return next(
                (zones[j]["part"] for j in range(i - 1, -1, -1)
                 if zones[j]["part"]), None
            )

        def next_labeled(i):
            return next(
                (zones[j]["part"] for j in range(i + 1, n)
                 if zones[j]["part"]), None
            )

        for i, z in enumerate(zones):
            if z["part"]:
                continue
            if z["position"]:
                z["part"] = prev_labeled(i) or next_labeled(i)
            else:
                z["part"] = next_labeled(i) or prev_labeled(i)
        return zones

    def extract_geometry_from_nc(self, doc_data: Dict) -> Geometry:
        """Extract geometry from NC pages (often more reliable than CO)."""
        pages = doc_data.get("pages", [])
        geometry = Geometry()

        for page in pages:
            text = normalize_symbol_font(page.get("text", ""))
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
        """Extract calculation parameters from NC pages.

        Every Phase 1 engineering value carries its own provenance entry in
        Calculations.provenance: {field: {page, source_text}}.
        """
        pages = doc_data.get("pages", [])
        calcs = Calculations()

        for page in pages:
            text = normalize_symbol_font(page.get("text", ""))
            page_num = page.get("page_num", 0)

            if not text:
                continue

            # Legacy generic fields (kept for backward compatibility).
            for field_name, patterns in self.CALCULATION_PATTERNS.items():
                val, pg, ctx = TextExtractor.extract_numeric(
                    text, patterns, page_num=page_num
                )
                if val is not None and getattr(calcs, field_name) is None:
                    setattr(calcs, field_name, val)
                    if calcs.source_page is None:
                        calcs.source_page = pg
                        calcs.source_text = ctx

            # Phase 1 fields - explicit provenance per field.
            for field_name, patterns in self.ENGINEERING_PATTERNS.items():
                if getattr(calcs, field_name) is not None:
                    continue
                val, pg, ctx = TextExtractor.extract_numeric(
                    text, patterns, page_num=page_num
                )
                if val is not None:
                    setattr(calcs, field_name, val)
                    calcs.provenance[field_name] = {
                        "page": pg,
                        "source_text": ctx,
                    }

            # tau_lim_mpa - sentence-level extraction.
            if calcs.tau_lim_mpa is None:
                m = re.search(
                    self.TAU_LIM_SENTENCE_PATTERN, text,
                    re.IGNORECASE | re.DOTALL,
                )
                if m:
                    val = self._parse_french_float(m.group(1))
                    if val is not None:
                        calcs.tau_lim_mpa = val
                        context_start = max(0, m.start() - 50)
                        context_end = min(len(text), m.end() + 50)
                        calcs.provenance["tau_lim_mpa"] = {
                            "page": page_num,
                            "source_text": text[context_start:context_end].strip(),
                        }

            # qmax - collect all matches; prefer the one carrying an explicit
            # unit marker over bare numbers.
            if calcs.qmax_t_ml is None and calcs.qmax_kn_m is None:
                matches = list(self.QMAX_PATTERN.finditer(text))
                chosen = next(
                    (m for m in matches if m.group("unit")), matches[0] if matches else None
                )
                if chosen is not None:
                    val = self._parse_french_float(chosen.group("val"))
                    unit_raw = chosen.group("unit") or ""
                    unit_norm = re.sub(r"\s+", "", unit_raw).lower()
                    if val is not None:
                        if unit_norm.startswith("t"):
                            calcs.qmax_t_ml = val
                            calcs.qmax_kn_m = round(val * G_STANDARD, 2)
                            formula = f"qmax_t_ml * {G_STANDARD}"
                        elif unit_norm.startswith("k"):
                            calcs.qmax_kn_m = val
                            formula = "extracted directly (kN/m)"
                        else:
                            # No explicit unit: keep raw only, no conversion.
                            calcs.qmax_t_ml = val
                            formula = None
                        prov = {
                            "page": page_num,
                            "source_text": chosen.group(0).strip(),
                        }
                        if formula:
                            prov["formula"] = formula
                        calcs.provenance["qmax"] = prov

        calcs.as_required_by_section = self._build_section_requirements(doc_data)
        return calcs

    def _build_section_requirements(self, doc_data: Dict) -> List[SectionRequirement]:
        """
        Build the per-section flexural demand list from the NC 'Ferraillage
        principal' table.

        as_required_cm2_m is the engineering requirement (design input).
        historical_adopted_* columns are carried along STRICTLY as reference
        for later validation - they must never feed the sizing algorithm.
        """
        requirements = []
        for row in self.extract_reinforcement_table(doc_data):
            requirements.append(SectionRequirement(
                part=row.get("part"),
                section=row.get("section"),
                position=row.get("position"),
                as_required_cm2_m=row.get("as_required_cm2_m"),
                source_page=row.get("source_page"),
                source_text=row.get("source_text"),
                historical_adopted_ferraillage=row.get("ferraillage_text"),
                historical_adopted_diameters_mm=row.get("diameters_mm"),
            ))
        return requirements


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
                if project.geometry is None:
                    from .schema import Geometry
                    project.geometry = Geometry()
                if not project.geometry.largeur and nc_geometry.largeur:
                    project.geometry.largeur = nc_geometry.largeur
                if not project.geometry.hauteur and nc_geometry.hauteur:
                    project.geometry.hauteur = nc_geometry.hauteur
                if not project.geometry.epaisseur and nc_geometry.epaisseur:
                    project.geometry.epaisseur = nc_geometry.epaisseur

                # NOTE (Phase 1): the former global "dominant diameter /
                # dominant spacing" derivation from the NC adopted table was
                # removed. The historical solution must never become a design
                # parameter. Section demands are carried by
                # project.calculations.as_required_by_section; sizing happens
                # in src/flexural_design.py.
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

        if project.geometry is None:
            from .schema import Geometry
            project.geometry = Geometry()
        if not project.geometry.largeur:
            missing.append("geometry.largeur")
        if not project.geometry.hauteur:
            missing.append("geometry.hauteur")
        if not project.geometry.epaisseur:
            missing.append("geometry.epaisseur")
        if project.materials is None:
            from .schema import Materials
            project.materials = Materials()
        if not project.materials.fc28:
            missing.append("materials.fc28")
        if not project.materials.fe:
            missing.append("materials.fe")
        if not project.materials.enrobage:
            missing.append("materials.enrobage")
        if project.reinforcement is None or not project.reinforcement.bars:
            missing.append("reinforcement.bars")

        project.missing_fields = missing

        return project

    def _load_doc(self, pdf_path: str) -> Optional[Dict]:
        """Load a single PDF and return as dict (text normalized)."""
        from .loader import PDFLoader
        from .textnorm import normalize_symbol_font

        loader = PDFLoader(str(Path(pdf_path).parent))
        doc = loader.load_single_pdf(pdf_path)
        if doc is None:
            return None
        pages = [
            {**p, "text": normalize_symbol_font(p.get("text", ""))}
            for p in doc.pages
        ]
        return {
            "path": doc.path,
            "filename": doc.filename,
            "doc_type": doc.doc_type,
            "family": doc.family,
            "ouvrage_id": doc.ouvrage_id,
            "reference": doc.reference,
            "pages": pages,
            "metadata": doc.metadata,
            "is_scanned": doc.is_scanned,
        }
