"""
main.py - Entry Point for Civil Agent
python main.py          -> generates ferraillage.dxf + nomenclature.xlsx
python main.py --audit  -> prints dataset audit and project index
"""
import sys
from pathlib import Path

from src.loader import PDFLoader, PDFDocument, PDFType, Family
from src.project_index import build_project_index, CompletenessStatus


def audit_mode(data_dir: str):
    """Full dataset audit: inventory, classification, project grouping."""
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

    # === Section 1: File Inventory ===
    print()
    print("=" * 60)
    print("DATASET AUDIT")
    print("=" * 60)
    print()
    print(f"Total PDF files: {len(documents)}")
    print()

    sorted_docs = sorted(doc_dicts, key=lambda d: d["filename"])
    for i, doc in enumerate(sorted_docs, 1):
        print(f"{i:02d}. {doc['filename']}")

    # === Section 2: Classification ===
    print()
    print("=" * 60)
    print("CLASSIFICATION")
    print("=" * 60)
    print()
    print(f"{'Filename':<55} {'Family':<8} {'Type':<6} {'Ouvrage ID':<15}")
    print("-" * 90)

    for doc in sorted_docs:
        fname = doc["filename"]
        family = doc["family"].value
        doc_type = doc["doc_type"].value
        ouvrage_id = doc["ouvrage_id"]
        print(f"{fname:<55} {family:<8} {doc_type:<6} {ouvrage_id:<15}")

    # === Section 3: Project Grouping ===
    projects = build_project_index(doc_dicts)
    sorted_ids = sorted(projects.keys())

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

    # === Section 4: Counts ===
    from collections import Counter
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
    print("DATASET ROLE: HISTORICAL PROJECT DATA")
    print("Future split (COMPLETE projects only):")
    print("  70% DEVELOPMENT")
    print("  20% VALIDATION")
    print("  10% FINAL BLIND TEST")
    print("=" * 60)


def main():
    """Main entry point"""
    data_dir = "./data"
    output_dir = "./output"

    if "--audit" in sys.argv:
        audit_mode(data_dir)
        return 0

    if len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
        data_dir = sys.argv[1]
    if len(sys.argv) > 2:
        output_dir = sys.argv[2]

    from src.agent import CivilAgent

    print("Civil Agent MVP - 52 PDFs Processing")
    print("=" * 60)

    agent = CivilAgent(data_dir=data_dir, output_dir=output_dir)

    try:
        results = agent.run()

        print("\n" + "=" * 60)
        print("RESULTS:")
        print(f"  Documents loaded: {results['documents_loaded']}")
        print(f"  Chunks created: {results['chunks_created']}")
        print(f"  NC documents parsed: {results['nc_documents']}")
        print(f"  DXF: {results['dxf_generated']}")
        print(f"  Excel: {results['excel_generated']}")
        print("=" * 60)

        return 0

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
