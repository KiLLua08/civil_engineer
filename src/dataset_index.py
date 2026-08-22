"""
dataset_index.py - Project-level dataset index.

Creates structured JSON records for all projects.
Never modifies the dataset facts.
"""
import json
from pathlib import Path
from typing import Dict, List, Optional

from .loader import PDFLoader, PDFDocument, PDFType, Family
from .project_index import build_project_index, CompletenessStatus


def build_dataset_index(data_dir: str) -> List[Dict]:
    """
    Build a project-level dataset index from all PDFs.
    Returns list of project records sorted by project_id.
    """
    loader = PDFLoader(data_dir)
    documents = loader.load_all_pdfs()

    doc_dicts = []
    for d in documents:
        doc_dicts.append({
            "path": d.path,
            "filename": d.filename,
            "doc_type": d.doc_type,
            "family": d.family,
            "ouvrage_id": d.ouvrage_id,
            "reference": d.reference,
            "pages": d.pages,
            "metadata": d.metadata,
            "is_scanned": d.is_scanned,
        })

    projects = build_project_index(doc_dicts)

    records = []
    for project_id in sorted(projects.keys()):
        p = projects[project_id]
        record = {
            "project_id": project_id,
            "family": p.family.value,
            "co_file": p.co_doc["filename"] if p.co_doc else None,
            "nc_file": p.nc_doc["filename"] if p.nc_doc else None,
            "fr_file": p.fr_doc["filename"] if p.fr_doc else None,
            "co_path": p.co_doc["path"] if p.co_doc else None,
            "nc_path": p.nc_doc["path"] if p.nc_doc else None,
            "fr_path": p.fr_doc["path"] if p.fr_doc else None,
            "status": p.status.value,
            "co_pages": len(p.co_doc["pages"]) if p.co_doc else 0,
            "nc_pages": len(p.nc_doc["pages"]) if p.nc_doc else 0,
            "fr_pages": len(p.fr_doc["pages"]) if p.fr_doc else 0,
        }
        records.append(record)

    return records


def save_dataset_index(records: List[Dict], output_dir: str = "./output"):
    """Save dataset index to JSON."""
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    filepath = output_path / "dataset_index.json"
    with open(filepath, "w") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)

    print(f"[INDEX] Saved {len(records)} project records to {filepath}")
    return filepath
