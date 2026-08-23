"""
inspector.py - Project inspection and engineering model extraction.

Produces structured artifacts for a specific project:
  - project_input.json: normalized engineering model (the pipeline input)
  - extraction_report.json: what was extracted, what's missing, with sources
  - co_extracted.json: CO geometry extraction details
  - nc_extracted.json: NC materials/calculations extraction details
  - fr_reference.json: historical FR for evaluation (NOT generation input)

The project_input.json is the normalized intermediate representation
that feeds the engineering calculation pipeline.
"""
import json
from pathlib import Path
from typing import Dict, List, Optional

from .dataset_index import build_dataset_index
from .extractor import ProjectExtractor
from .schema import ProjectData


def inspect_project(project_id: str, data_dir: str = "./data", output_dir: str = "./output") -> Dict:
    """
    Inspect a project and generate structured artifacts.

    Creates:
    - artifacts/{project_id}/project_input.json
    - artifacts/{project_id}/extraction_report.json
    - artifacts/{project_id}/co_extracted.json
    - artifacts/{project_id}/nc_extracted.json
    - artifacts/{project_id}/fr_reference.json
    """
    records = build_dataset_index(data_dir)

    project_record = None
    for r in records:
        if r["project_id"] == project_id:
            project_record = r
            break

    if project_record is None:
        print(f"[INSPECT] Project {project_id} not found")
        return {"error": f"Project {project_id} not found"}

    print(f"[INSPECT] Extracting {project_id}...")
    print(f"  CO: {project_record.get('co_file', '(missing)')}")
    print(f"  NC: {project_record.get('nc_file', '(missing)')}")
    print(f"  FR: {project_record.get('fr_file', '(missing)')}")

    extractor = ProjectExtractor()
    project_data = extractor.extract_project(project_id, project_record)

    artifact_dir = Path(output_dir) / "artifacts" / project_id.replace(".", "_")
    artifact_dir.mkdir(parents=True, exist_ok=True)

    _save_project_input(project_data, artifact_dir)
    _save_extraction_report(project_data, artifact_dir)
    _save_co_json(project_data, artifact_dir)
    _save_nc_json(project_data, artifact_dir)
    _save_fr_json(project_data, artifact_dir)

    _print_extraction_summary(project_data)

    return project_data.to_dict()


def _calculations_dict(calcs) -> Dict:
    """Serialize Calculations incl. Phase 1 engineering fields + provenance."""
    if calcs is None:
        return None
    return {
        # legacy fields
        "tau_max": calcs.tau_max,
        "tau_lim": calcs.tau_lim,
        "qmax": calcs.qmax,
        "as_min": calcs.as_min,
        "as_max": calcs.as_max,
        "mu": calcs.mu,
        # Phase 1 engineering fields
        "qmax_t_ml": calcs.qmax_t_ml,
        "qmax_kn_m": calcs.qmax_kn_m,
        "tau_u_max_mpa": calcs.tau_u_max_mpa,
        "tau_lim_mpa": calcs.tau_lim_mpa,
        "as_min_nc_cm2_m": calcs.as_min_nc_cm2_m,
        "as_required_by_section": [
            {
                "part": s.part,
                "section": s.section,
                "position": s.position,
                "as_required_cm2_m": s.as_required_cm2_m,
                "source_page": s.source_page,
                "source_text": s.source_text,
                # historical reference only - never a design input
                "historical_adopted_ferraillage": (
                    s.historical_adopted_ferraillage
                ),
            }
            for s in (calcs.as_required_by_section or [])
        ],
        "provenance": calcs.provenance,
    }


def _save_project_input(project: ProjectData, artifact_dir: Path):
    """
    Save project_input.json - the normalized engineering model.

    This is the canonical representation that feeds the calculation pipeline.
    Missing fields are explicitly null with source tracking.
    """
    data = {
        "project_id": project.project_id,
        "family": project.family,
        "status": project.status,
        "source_files": {
            "co": project.co_file,
            "nc": project.nc_file,
            "fr": project.fr_file,
        },
        "geometry": {
            "largeur_m": project.geometry.largeur if project.geometry else None,
            "hauteur_m": project.geometry.hauteur if project.geometry else None,
            "epaisseur_m": project.geometry.epaisseur if project.geometry else None,
            "longueur_m": project.geometry.longueur if project.geometry else None,
            "description": project.geometry.description if project.geometry else None,
        },
        "materials": {
            "fc28_mpa": project.materials.fc28 if project.materials else None,
            "fe_mpa": project.materials.fe if project.materials else None,
            "enrobage_cm": project.materials.enrobage if project.materials else None,
        },
        "calculations": _calculations_dict(project.calculations),
        "reinforcement_extracted": {
            "bar_count": len(project.reinforcement.bars) if project.reinforcement else 0,
            "bars": [
                {
                    "mark": b.mark,
                    "diameter_mm": b.diameter,
                    "spacing_mm": b.spacing,
                    "quantity": b.quantity,
                    "location": b.location,
                }
                for b in (project.reinforcement.bars if project.reinforcement else [])
            ],
        },
        "missing_fields": project.missing_fields,
        "validation_status": "sufficient" if not project.missing_fields else "insufficient",
    }

    filepath = artifact_dir / "project_input.json"
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"  Saved: {filepath}")


def _save_extraction_report(project: ProjectData, artifact_dir: Path):
    """
    Save extraction_report.json - detailed report of what was extracted.

    Every extracted value has source tracking (page number, source text).
    Missing fields are explicitly listed.
    """
    data = {
        "project_id": project.project_id,
        "extraction_summary": {
            "geometry_extracted": bool(project.geometry and (
                project.geometry.largeur or project.geometry.hauteur or project.geometry.epaisseur
            )),
            "materials_extracted": bool(project.materials and (
                project.materials.fc28 or project.materials.fe or project.materials.enrobage
            )),
            "calculations_extracted": bool(project.calculations and (
                project.calculations.tau_max or project.calculations.qmax
            )),
            "reinforcement_extracted": bool(project.reinforcement and project.reinforcement.bars),
        },
        "geometry_source": {
            "largeur": {
                "value": project.geometry.largeur if project.geometry else None,
                "source_page": project.geometry.source_page if project.geometry else None,
            },
            "hauteur": {
                "value": project.geometry.hauteur if project.geometry else None,
                "source_page": project.geometry.source_page if project.geometry else None,
            },
            "epaisseur": {
                "value": project.geometry.epaisseur if project.geometry else None,
                "source_page": project.geometry.source_page if project.geometry else None,
            },
        },
        "materials_source": {
            "fc28": {
                "value": project.materials.fc28 if project.materials else None,
                "source_page": project.materials.source_page if project.materials else None,
                "source_text": project.materials.source_text if project.materials else None,
            },
            "fe": {
                "value": project.materials.fe if project.materials else None,
                "source_page": project.materials.source_page if project.materials else None,
                "source_text": project.materials.source_text if project.materials else None,
            },
            "enrobage": {
                "value": project.materials.enrobage if project.materials else None,
                "source_page": project.materials.source_page if project.materials else None,
                "source_text": project.materials.source_text if project.materials else None,
            },
        },
        "document_status": {
            "co": {
                "pages_total": project.co_extracted.pages_total if project.co_extracted else 0,
                "pages_with_text": project.co_extracted.pages_with_text if project.co_extracted else 0,
                "is_scanned": project.co_extracted.is_scanned if project.co_extracted else True,
            },
            "nc": {
                "pages_total": project.nc_extracted.pages_total if project.nc_extracted else 0,
                "pages_with_text": project.nc_extracted.pages_with_text if project.nc_extracted else 0,
                "is_scanned": project.nc_extracted.is_scanned if project.nc_extracted else False,
            },
            "fr": {
                "pages_total": project.fr_extracted.pages_total if project.fr_extracted else 0,
                "pages_with_text": project.fr_extracted.pages_with_text if project.fr_extracted else 0,
                "is_scanned": project.fr_extracted.is_scanned if project.fr_extracted else True,
            },
        },
        "missing_fields": project.missing_fields,
        "extraction_notes": [],
    }

    # Phase 1 engineering fields with per-field provenance.
    if project.calculations:
        data["engineering_extraction"] = {
            "qmax": {
                "value_t_ml": project.calculations.qmax_t_ml,
                "value_kn_m": project.calculations.qmax_kn_m,
                **(project.calculations.provenance or {}).get("qmax", {}),
            },
            "tau_u_max_mpa": {
                "value": project.calculations.tau_u_max_mpa,
                **(project.calculations.provenance or {}).get(
                    "tau_u_max_mpa", {}
                ),
            },
            "tau_lim_mpa": {
                "value": project.calculations.tau_lim_mpa,
                **(project.calculations.provenance or {}).get(
                    "tau_lim_mpa", {}
                ),
            },
            "as_min_nc_cm2_m": {
                "value": project.calculations.as_min_nc_cm2_m,
                **(project.calculations.provenance or {}).get(
                    "as_min_nc_cm2_m", {}
                ),
            },
            "as_required_by_section": [
                {
                    "section": s.section,
                    "position": s.position,
                    "value_cm2_m": s.as_required_cm2_m,
                    "source_page": s.source_page,
                    "source_text": s.source_text,
                    "role_note": (
                        "demand = design input; adopted ferraillage in "
                        "same row = historical reference only"
                    ),
                }
                for s in (project.calculations.as_required_by_section or [])
            ],
        }

    if project.co_extracted and project.co_extracted.is_scanned:
        data["extraction_notes"].append(
            "CO is scanned - text extraction limited. Geometry extracted from NC instead."
        )
    if project.fr_extracted and project.fr_extracted.is_scanned:
        data["extraction_notes"].append(
            "FR is scanned - reinforcement extraction not possible without OCR. "
            "FR is evaluation reference only, not generation input."
        )
    if not project.missing_fields:
        data["extraction_notes"].append("All required fields extracted successfully.")

    filepath = artifact_dir / "extraction_report.json"
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"  Saved: {filepath}")


def _save_co_json(project: ProjectData, artifact_dir: Path):
    """Save co_extracted.json with CO geometry."""
    data = {
        "project_id": project.project_id,
        "doc_type": "CO",
        "filename": project.co_file,
        "geometry": None,
        "missing_fields": [],
        "extraction_notes": [],
    }

    if project.geometry:
        data["geometry"] = {
            "largeur": project.geometry.largeur,
            "hauteur": project.geometry.hauteur,
            "epaisseur": project.geometry.epaisseur,
            "longueur": project.geometry.longueur,
            "description": project.geometry.description,
            "source_page": project.geometry.source_page,
            "source_text": project.geometry.source_text,
        }

    if project.co_extracted:
        data["pages_total"] = project.co_extracted.pages_total
        data["pages_with_text"] = project.co_extracted.pages_with_text
        data["is_scanned"] = project.co_extracted.is_scanned

    missing = []
    if not project.geometry or not project.geometry.largeur:
        missing.append("geometry.largeur")
    if not project.geometry or not project.geometry.hauteur:
        missing.append("geometry.hauteur")
    if not project.geometry or not project.geometry.epaisseur:
        missing.append("geometry.epaisseur")
    data["missing_fields"] = missing

    filepath = artifact_dir / "co_extracted.json"
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"  Saved: {filepath}")


def _save_nc_json(project: ProjectData, artifact_dir: Path):
    """Save nc_extracted.json with materials and calculations."""
    data = {
        "project_id": project.project_id,
        "doc_type": "NC",
        "filename": project.nc_file,
        "materials": None,
        "calculations": None,
        "missing_fields": [],
        "extraction_notes": [],
    }

    if project.materials:
        data["materials"] = {
            "fc28": project.materials.fc28,
            "fe": project.materials.fe,
            "enrobage": project.materials.enrobage,
            "source_page": project.materials.source_page,
            "source_text": project.materials.source_text,
        }

    if project.calculations:
        data["calculations"] = _calculations_dict(project.calculations)

    if project.nc_extracted:
        data["pages_total"] = project.nc_extracted.pages_total
        data["pages_with_text"] = project.nc_extracted.pages_with_text
        data["is_scanned"] = project.nc_extracted.is_scanned

    missing = []
    if not project.materials or not project.materials.fc28:
        missing.append("materials.fc28")
    if not project.materials or not project.materials.fe:
        missing.append("materials.fe")
    if not project.materials or not project.materials.enrobage:
        missing.append("materials.enrobage")
    data["missing_fields"] = missing

    filepath = artifact_dir / "nc_extracted.json"
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"  Saved: {filepath}")


def _save_fr_json(project: ProjectData, artifact_dir: Path):
    """Save fr_reference.json with reinforcement reference data."""
    data = {
        "project_id": project.project_id,
        "doc_type": "FR",
        "filename": project.fr_file,
        "role": "evaluation_reference",
        "note": "This FR is historical ground truth for evaluation only. "
                "It is NOT an input to the generation pipeline.",
        "reinforcement": None,
        "missing_fields": [],
        "extraction_notes": [],
    }

    if project.reinforcement:
        bars_data = []
        for bar in project.reinforcement.bars:
            bar_dict = {}
            if bar.mark is not None:
                bar_dict["mark"] = bar.mark
            if bar.diameter is not None:
                bar_dict["diameter"] = bar.diameter
            if bar.spacing is not None:
                bar_dict["spacing"] = bar.spacing
            if bar.quantity is not None:
                bar_dict["quantity"] = bar.quantity
            if bar.location is not None:
                bar_dict["location"] = bar.location
            if bar.shape is not None:
                bar_dict["shape"] = bar.shape
            if bar.dimensions is not None:
                bar_dict["dimensions"] = {
                    "length": bar.dimensions.length,
                    "width": bar.dimensions.width,
                    "height": bar.dimensions.height,
                }
            if bar.source_page is not None:
                bar_dict["source_page"] = bar.source_page
            if bar.source_text is not None:
                bar_dict["source_text"] = bar.source_text
            bars_data.append(bar_dict)

        data["reinforcement"] = {
            "bars": bars_data,
            "source_pages": project.reinforcement.source_pages,
            "has_raw_text": project.reinforcement.raw_text is not None,
        }

    if project.fr_extracted:
        data["pages_total"] = project.fr_extracted.pages_total
        data["pages_with_text"] = project.fr_extracted.pages_with_text
        data["is_scanned"] = project.fr_extracted.is_scanned

    missing = []
    if not project.reinforcement or not project.reinforcement.bars:
        missing.append("reinforcement.bars")
    data["missing_fields"] = missing

    filepath = artifact_dir / "fr_reference.json"
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"  Saved: {filepath}")


def _print_extraction_summary(project: ProjectData):
    """Print extraction summary to terminal."""
    print()
    print("=" * 60)
    print(f"EXTRACTION SUMMARY: {project.project_id}")
    print("=" * 60)

    print()
    print("EXTRACTED:")
    if project.geometry:
        if project.geometry.largeur:
            print(f"  geometry.largeur = {project.geometry.largeur} m (page {project.geometry.source_page})")
        if project.geometry.hauteur:
            print(f"  geometry.hauteur = {project.geometry.hauteur} m (page {project.geometry.source_page})")
        if project.geometry.epaisseur:
            print(f"  geometry.epaisseur = {project.geometry.epaisseur} m")
    if project.materials:
        if project.materials.fc28:
            print(f"  materials.fc28 = {project.materials.fc28} MPa (page {project.materials.source_page})")
        if project.materials.fe:
            print(f"  materials.fe = {project.materials.fe} MPa")
        if project.materials.enrobage:
            print(f"  materials.enrobage = {project.materials.enrobage} cm")
    if project.calculations:
        for field in ["tau_max", "tau_lim", "qmax", "as_min", "as_max", "mu"]:
            val = getattr(project.calculations, field, None)
            if val is not None:
                print(f"  calculations.{field} = {val}")
        for field in [
            "qmax_t_ml", "qmax_kn_m", "tau_u_max_mpa",
            "tau_lim_mpa", "as_min_nc_cm2_m",
        ]:
            val = getattr(project.calculations, field, None)
            if val is not None:
                print(f"  calculations.{field} = {val}")
        n_sections = len(project.calculations.as_required_by_section or [])
        if n_sections:
            print(
                f"  calculations.as_required_by_section = {n_sections} "
                f"sections"
            )
            for s in project.calculations.as_required_by_section:
                print(
                    f"    [{s.section}] {s.part} {s.position}: "
                    f"As={s.as_required_cm2_m} cm2/m (p.{s.source_page})"
                )
    if project.reinforcement and project.reinforcement.bars:
        print(f"  reinforcement.bars = {len(project.reinforcement.bars)} items")

    print()
    print("MISSING:")
    if project.missing_fields:
        for field in project.missing_fields:
            print(f"  - {field}")
    else:
        print("  (none)")

    print()
    print("FILE INFO:")
    if project.co_extracted:
        print(f"  CO: {project.co_extracted.pages_total} pages, "
              f"{project.co_extracted.pages_with_text} with text, "
              f"scanned={project.co_extracted.is_scanned}")
    if project.nc_extracted:
        print(f"  NC: {project.nc_extracted.pages_total} pages, "
              f"{project.nc_extracted.pages_with_text} with text, "
              f"scanned={project.nc_extracted.is_scanned}")
    if project.fr_extracted:
        print(f"  FR: {project.fr_extracted.pages_total} pages, "
              f"{project.fr_extracted.pages_with_text} with text, "
              f"scanned={project.fr_extracted.is_scanned}")

    print("=" * 60)
