"""
main.py - MVP Entry Point for Civil Agent
python main.py          -> generates ferraillage.dxf + nomenclature.xlsx
python main.py --audit  -> prints project index table
"""
import sys
from pathlib import Path
from collections import defaultdict

from src.loader import PDFLoader, PDFDocument
from src.project_index import build_project_index, CompletenessStatus


def audit_mode(data_dir: str):
    """Print project index table: Ouvrage | CO | NC | FR | Status"""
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
    print(f"{'Ouvrage':<20} {'CO':<6} {'NC':<6} {'FR':<6} {'Status':<12}")
    print("-" * 55)

    for ouv_id in sorted_ids:
        p = projects[ouv_id]
        co_mark = "OK" if p.has_co else "--"
        nc_mark = "OK" if p.has_nc else "--"
        fr_mark = "OK" if p.has_fr else "--"
        status = p.status.value
        print(f"{ouv_id:<20} {co_mark:<6} {nc_mark:<6} {fr_mark:<6} {status:<12}")

    print("-" * 55)
    total = len(projects)
    complete = sum(1 for p in projects.values() if p.status == CompletenessStatus.COMPLETE)
    partial = sum(1 for p in projects.values() if p.status == CompletenessStatus.PARTIAL)
    incomplete = sum(1 for p in projects.values() if p.status == CompletenessStatus.INCOMPLETE)
    print(f"Total: {total} ouvrages | Complete: {complete} | Partial: {partial} | Incomplete: {incomplete}")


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
