"""
tests/test_dataset.py
Tests for dataset discovery, classification, and project grouping.
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path
from src.loader import PDFLoader, PDFClassifier, PDFType, Family
from src.project_index import build_project_index, CompletenessStatus


DATA_DIR = str(Path(__file__).parent.parent / "data")

_loader = PDFLoader(DATA_DIR)
_cached_files = None
_cached_docs = None


def get_files():
    global _cached_files
    if _cached_files is None:
        _cached_files = _loader._find_all_pdfs()
    return _cached_files


def get_docs():
    global _cached_docs
    if _cached_docs is None:
        _cached_docs = _loader.load_all_pdfs()
    return _cached_docs


def get_doc_dicts():
    docs = get_docs()
    return [{
        "path": d.path,
        "filename": d.filename,
        "doc_type": d.doc_type,
        "family": d.family,
        "ouvrage_id": d.ouvrage_id,
        "reference": d.reference,
        "pages": d.pages,
        "metadata": d.metadata,
        "is_scanned": d.is_scanned,
    } for d in docs]


class TestDatasetDiscovery:
    """Tests 1, 2, 5: dedup, 52 real PDFs, no duplicate physical paths."""

    def test_exactly_52_pdfs(self):
        files = get_files()
        assert len(files) == 52, f"Expected 52 PDFs, found {len(files)}"

    def test_no_duplicate_resolved_paths(self):
        files = get_files()
        resolved = [str(Path(f).resolve()) for f in files]
        assert len(resolved) == len(set(resolved)), "Duplicate resolved paths found"

    def test_all_files_are_pdf(self):
        files = get_files()
        for f in files:
            assert f.lower().endswith(".pdf"), f"Not a PDF: {f}"

    def test_all_files_are_unique(self):
        files = get_files()
        basenames = [os.path.basename(f) for f in files]
        assert len(basenames) == len(set(basenames)), "Duplicate basenames found"

    def test_pdf_pdf_upper_dedup(self):
        """*.pdf and *.PDF patterns must not create duplicates."""
        files = get_files()
        lower_map = {}
        for f in files:
            key = str(Path(f).resolve()).lower()
            assert key not in lower_map, f"Case-insensitive duplicate: {f} vs {lower_map[key]}"
            lower_map[key] = f


class TestClassification:
    """Tests 3, 4: every file classified as CO/NC/FR, OH/OD family."""

    def setup_method(self):
        self.documents = get_docs()

    def test_all_classified(self):
        for doc in self.documents:
            assert doc.doc_type in [PDFType.CO, PDFType.NC, PDFType.FR], \
                f"{doc.filename} has invalid doc_type: {doc.doc_type}"

    def test_all_families(self):
        for doc in self.documents:
            assert doc.family in [Family.OH, Family.OD], \
                f"{doc.filename} has invalid family: {doc.family}"

    def test_only_three_doc_types(self):
        types = set(d.doc_type for d in self.documents)
        assert types == {PDFType.CO, PDFType.NC, PDFType.FR}, \
            f"Unexpected doc types: {types}"

    def test_only_two_families(self):
        families = set(d.family for d in self.documents)
        assert families == {Family.OH, Family.OD}, \
            f"Unexpected families: {families}"

    def test_type_counts(self):
        from collections import Counter
        counts = Counter(d.doc_type.value for d in self.documents)
        assert counts["CO"] + counts["NC"] + counts["FR"] == 52

    def test_no_oh_od_as_doctype(self):
        """OH/OD must never appear as doc_type."""
        for doc in self.documents:
            assert doc.doc_type.value not in ("OH", "OD"), \
                f"{doc.filename} has OH/OD as doc_type"


class TestProjectGrouping:
    """Test 6: deterministic project grouping."""

    def setup_method(self):
        self.doc_dicts = get_doc_dicts()

    def test_deterministic_output(self):
        p1 = build_project_index(self.doc_dicts)
        p2 = build_project_index(self.doc_dicts)
        assert list(p1.keys()) == list(p2.keys()), "Non-deterministic grouping"

    def test_all_projects_have_family(self):
        projects = build_project_index(self.doc_dicts)
        for pid, p in projects.items():
            assert p.family in [Family.OH, Family.OD], \
                f"Project {pid} has invalid family: {p.family}"

    def test_no_project_has_oh_od_doctype(self):
        projects = build_project_index(self.doc_dicts)
        for pid, p in projects.items():
            for attr in ["co_doc", "nc_doc", "fr_doc"]:
                doc = getattr(p, attr)
                if doc:
                    assert doc["doc_type"].value in ("CO", "NC", "FR"), \
                        f"Project {pid} {attr} has invalid type"

    def test_total_projects_18(self):
        projects = build_project_index(self.doc_dicts)
        assert len(projects) == 18, f"Expected 18 projects, got {len(projects)}: {sorted(projects.keys())}"

    def test_od1_not_split(self):
        """OD1 files from OH and OD families must be ONE project."""
        projects = build_project_index(self.doc_dicts)
        assert "OD1" in projects
        p = projects["OD1"]
        assert p.has_co
        assert p.has_nc
        assert p.has_fr
        assert p.status == CompletenessStatus.COMPLETE


def run_tests():
    """Run all tests and print results."""
    test_classes = [
        TestDatasetDiscovery,
        TestClassification,
        TestProjectGrouping,
    ]

    total = 0
    passed = 0
    failed = 0
    errors = []

    for cls in test_classes:
        instance = cls()
        methods = [m for m in dir(instance) if m.startswith("test_")]
        for method_name in sorted(methods):
            total += 1
            method = getattr(instance, method_name)
            try:
                if hasattr(instance, "setup_method"):
                    instance.setup_method()
                method()
                passed += 1
                print(f"  PASS  {cls.__name__}.{method_name}")
            except AssertionError as e:
                failed += 1
                errors.append((f"{cls.__name__}.{method_name}", str(e)))
                print(f"  FAIL  {cls.__name__}.{method_name}: {e}")
            except Exception as e:
                failed += 1
                errors.append((f"{cls.__name__}.{method_name}", str(e)))
                print(f"  ERROR {cls.__name__}.{method_name}: {e}")

    print()
    print(f"Results: {passed}/{total} passed, {failed} failed")
    if errors:
        print("Failures:")
        for name, msg in errors:
            print(f"  {name}: {msg}")

    return failed == 0


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
