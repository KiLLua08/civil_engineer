"""
project_index.py - Ouvrage Project Model & Indexing
Groups PDFs into engineering projects by ouvrage.
"""
from enum import Enum
from typing import Dict, List, Optional
from dataclasses import dataclass, field

from .loader import PDFType, Family


class CompletenessStatus(Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    INCOMPLETE = "incomplete"


@dataclass
class OuvrageProject:
    ouvrage_id: str
    family: Family
    logical_name: str = ""
    co_doc: Optional[Dict] = None
    nc_doc: Optional[Dict] = None
    fr_doc: Optional[Dict] = None

    @property
    def status(self) -> CompletenessStatus:
        docs = [self.co_doc, self.nc_doc, self.fr_doc]
        filled = sum(1 for d in docs if d is not None)
        if filled == 3:
            return CompletenessStatus.COMPLETE
        elif filled > 0:
            return CompletenessStatus.PARTIAL
        return CompletenessStatus.INCOMPLETE

    @property
    def has_co(self) -> bool:
        return self.co_doc is not None

    @property
    def has_nc(self) -> bool:
        return self.nc_doc is not None

    @property
    def has_fr(self) -> bool:
        return self.fr_doc is not None


def parse_filename(filename: str) -> Optional[Dict]:
    """
    Parse EXE-GC-[OH/OD]-[CO/FR/NC]-NNNN-X (logical_name).pdf
    parts[2] = family (OH/OD)
    parts[3] = document type (CO/FR/NC)
    parts[4] = ouvrage number

    Logical ouvrage extracted from parentheses, e.g. "OH1.1", "OH8.bis".
    """
    import os
    import re

    basename = os.path.basename(filename)
    clean = basename.upper()
    if clean.endswith(".PDF"):
        clean = clean[:-4]

    parts = clean.split("-")
    if len(parts) < 5:
        return None

    family_str = parts[2]
    doc_type_str = parts[3]
    ouvrage_number = parts[4]

    if family_str not in ("OH", "OD"):
        return None
    if doc_type_str not in ("CO", "FR", "NC"):
        return None

    logical_match = re.search(r'\(([^)]+)\)', basename, re.IGNORECASE)
    if logical_match:
        logical_name = logical_match.group(1).strip()
        logical_name = re.sub(r'plan\s+de\s+ferraillage\s*', '', logical_name, flags=re.IGNORECASE)
        logical_name = re.sub(r'plan\s+de\s+coffrage\s*', '', logical_name, flags=re.IGNORECASE)
        logical_name = re.sub(r'ferraillage\s*', '', logical_name, flags=re.IGNORECASE)
        logical_name = re.sub(r'note\s+calcul\s*', '', logical_name, flags=re.IGNORECASE)
        logical_name = logical_name.strip()
    else:
        logical_name = f"{family_str}-{ouvrage_number}"

    ouvrage_id = f"{family_str}-{logical_name}"

    return {
        "family": Family(family_str),
        "doc_type": PDFType(doc_type_str),
        "ouvrage_id": ouvrage_id,
        "ouvrage_number": ouvrage_number,
        "logical_name": logical_name,
        "reference": "-".join(parts[:5]),
    }


def build_project_index(documents: List[Dict]) -> Dict[str, OuvrageProject]:
    """
    Group documents into OuvrageProject by ouvrage_id.
    Returns dict of ouvrage_id -> OuvrageProject.
    """
    projects: Dict[str, OuvrageProject] = {}

    for doc in documents:
        filename = doc.get("filename", "")
        parsed = parse_filename(filename)
        if parsed is None:
            continue

        ouvrage_id = parsed["ouvrage_id"]
        family = parsed["family"]
        doc_type = parsed["doc_type"]

        if ouvrage_id not in projects:
            projects[ouvrage_id] = OuvrageProject(
                ouvrage_id=ouvrage_id,
                family=family,
                logical_name=parsed.get("logical_name", ""),
            )

        project = projects[ouvrage_id]

        if doc_type == PDFType.CO and project.co_doc is None:
            project.co_doc = doc
        elif doc_type == PDFType.NC and project.nc_doc is None:
            project.nc_doc = doc
        elif doc_type == PDFType.FR and project.fr_doc is None:
            project.fr_doc = doc

    return projects
