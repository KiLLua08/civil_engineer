"""
main.py - Entry Point for Civil Agent

Engineering Automation Pipeline:
  PLAN DE COFFRAGE + NOTE DE CALCUL
            |
      ENGINEERING MODEL
            |
        CALCULATIONS
            |
   FERRAILLAGE DESIGN
            |
   PLAN DE FERRAILLAGE
            |
     NOMENCLATURE

Commands:
  python main.py audit                     -> dataset audit (52 PDFs, 18 projects)
  python main.py split                     -> 12/3/2 project split
  python main.py inspect <project_id>      -> extract engineering model from project
  python main.py generate <project_id>     -> full pipeline: CO+NC -> FR -> nomenclature
"""
import sys
from pathlib import Path


def cmd_audit(data_dir: str):
    """Print full dataset audit."""
    from src.loader import PDFLoader, PDFType, Family
    from src.project_index import build_project_index, CompletenessStatus
    from collections import Counter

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
    sorted_ids = sorted(projects.keys())

    print()
    print("=" * 60)
    print("DATASET AUDIT - HISTORICAL PROJECT DATA")
    print("=" * 60)
    print()
    print(f"Total PDF files: {len(documents)}")

    sorted_docs = sorted(doc_dicts, key=lambda d: d["filename"])
    print()
    for i, doc in enumerate(sorted_docs, 1):
        print(f"{i:02d}. {doc['filename']}")

    print()
    print("=" * 60)
    print("CLASSIFICATION")
    print("=" * 60)
    print()
    print(f"{'Filename':<55} {'Family':<8} {'Type':<6}")
    print("-" * 75)
    for doc in sorted_docs:
        print(f"{doc['filename']:<55} {doc['family'].value:<8} {doc['doc_type'].value:<6}")

    print()
    print("=" * 60)
    print("PROJECT GROUPING")
    print("=" * 60)
    for ouv_id in sorted_ids:
        p = projects[ouv_id]
        print()
        print(f"  {ouv_id}")
        print(f"  Family: {p.family.value}")
        co_name = p.co_doc["filename"] if p.co_doc else "(missing)"
        nc_name = p.nc_doc["filename"] if p.nc_doc else "(missing)"
        fr_name = p.fr_doc["filename"] if p.fr_doc else "(missing)"
        print(f"  CO: {co_name}")
        print(f"  NC: {nc_name}")
        print(f"  FR: {fr_name}")
        print(f"  Status: {p.status.value.upper()}")

    type_counts = Counter(d.doc_type.value for d in documents)
    family_counts = Counter(d.family.value for d in documents)
    complete = sum(1 for p in projects.values() if p.status == CompletenessStatus.COMPLETE)
    partial = sum(1 for p in projects.values() if p.status == CompletenessStatus.PARTIAL)

    print()
    print("=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print()
    print(f"Total PDFs: {len(documents)}")
    print(f"Total projects: {len(projects)}")
    print()
    print("Document type counts:")
    for t in ["CO", "NC", "FR"]:
        print(f"  {t}: {type_counts.get(t, 0)}")
    print()
    print("Family counts:")
    for f in ["OH", "OD"]:
        print(f"  {f}: {family_counts.get(f, 0)}")
    print()
    print(f"Complete projects: {complete}")
    print(f"Partial projects: {partial}")
    print()
    print("=" * 60)
    print("HISTORICAL PROJECT DATA (not a training dataset)")
    print("Complete projects split: 12 DEV / 3 VAL / 2 BLIND TEST")
    print("=" * 60)


def cmd_split(data_dir: str, output_dir: str):
    """Create deterministic project split."""
    from src.dataset_index import build_dataset_index
    from src.splitter import save_split

    print("=" * 60)
    print("PROJECT SPLIT - HISTORICAL DATA")
    print("=" * 60)
    print()

    records = build_dataset_index(data_dir)
    print()
    print(f"Total projects: {len(records)}")
    complete = sum(1 for r in records if r["status"] == "complete")
    partial = sum(1 for r in records if r["status"] != "complete")
    print(f"Complete: {complete}")
    print(f"Partial: {partial}")
    print()
    print("Splitting by complete project (12/3/2)...")
    print()

    files = save_split(records, output_dir)

    print()
    print("=" * 60)
    print("SPLIT COMPLETE")
    print("=" * 60)
    for name, path in files.items():
        print(f"  {path}")


def cmd_inspect(project_id: str, data_dir: str, output_dir: str):
    """Inspect a project and extract engineering model."""
    from src.inspector import inspect_project

    print("=" * 60)
    print(f"PROJECT INSPECTION: {project_id}")
    print("=" * 60)
    print()

    result = inspect_project(project_id, data_dir, output_dir)

    if "error" in result:
        print(f"Error: {result['error']}")
        return 1

    print()
    print("Artifacts generated in:", Path(output_dir) / "artifacts" / project_id.replace(".", "_"))
    return 0


def cmd_generate(project_id: str, data_dir: str, output_dir: str):
    """
    Run the full engineering pipeline on one project.

    Pipeline:
      CO + NC -> engineering model -> calculations -> reinforcement design
      -> generated FR -> DXF -> nomenclature -> validation against historical FR
    """
    from src.agent import CivilAgent

    print("=" * 60)
    print(f"ENGINEERING PIPELINE: {project_id}")
    print("=" * 60)
    print()

    agent = CivilAgent(data_dir=data_dir, output_dir=output_dir)
    result = agent.generate_ferraillage(project_id)

    if result.get("error"):
        print(f"\nError: {result['error']}")
        return 1

    print()
    print("=" * 60)
    print("PIPELINE COMPLETE")
    print("=" * 60)
    print(f"  Artifacts: {output_dir}/artifacts/{project_id.replace('.', '_')}/")
    return 0


def main():
    """Main entry point."""
    data_dir = "./data"
    output_dir = "./output"

    if len(sys.argv) < 2:
        print("Civil Engineering Automation Pipeline")
        print()
        print("Commands:")
        print("  python main.py audit                          dataset audit")
        print("  python main.py split                          project split")
        print("  python main.py inspect <project_id>           extract engineering model")
        print("  python main.py generate <project_id>          full pipeline")
        return 1

    command = sys.argv[1].lower()

    if command == "audit":
        cmd_audit(data_dir)
        return 0

    elif command == "split":
        cmd_split(data_dir, output_dir)
        return 0

    elif command == "inspect":
        if len(sys.argv) < 3:
            print("Usage: python main.py inspect <project_id>")
            return 1
        project_id = sys.argv[2]
        return cmd_inspect(project_id, data_dir, output_dir)

    elif command == "generate":
        if len(sys.argv) < 3:
            print("Usage: python main.py generate <project_id>")
            return 1
        project_id = sys.argv[2]
        return cmd_generate(project_id, data_dir, output_dir)

    else:
        print(f"Unknown command: {command}")
        print("Available: audit, split, inspect, generate")
        return 1


if __name__ == "__main__":
    sys.exit(main())
