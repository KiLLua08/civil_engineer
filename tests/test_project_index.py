"""
tests/test_project_index.py
Tests for filename classification and project matching.
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.loader import PDFClassifier, PDFType, Family
from src.project_index import parse_filename, build_project_index, CompletenessStatus


class TestFilenameClassification:
    """Test PDFClassifier.classify_by_filename"""

    def test_od_co(self):
        doc_type, family, ouvrage_id = PDFClassifier.classify_by_filename(
            "EXE-GC-OD-CO-4081-A (plan de coffrage OD2).pdf"
        )
        assert doc_type == PDFType.CO
        assert family == Family.OD
        assert ouvrage_id == "OD-4081"

    def test_oh_nc(self):
        doc_type, family, ouvrage_id = PDFClassifier.classify_by_filename(
            "EXE-GC-OH-NC-4020-B (note calcul OH1.1).pdf"
        )
        assert doc_type == PDFType.NC
        assert family == Family.OH
        assert ouvrage_id == "OH-4020"

    def test_oh_fr(self):
        doc_type, family, ouvrage_id = PDFClassifier.classify_by_filename(
            "EXE-GC-OH-FR-4022-B (plan de ferraillage OH1.1).pdf"
        )
        assert doc_type == PDFType.FR
        assert family == Family.OH
        assert ouvrage_id == "OH-4022"

    def test_od_fr(self):
        doc_type, family, ouvrage_id = PDFClassifier.classify_by_filename(
            "EXE-GC-OD-FR-4070-B(Plan de ferraillage OD1).pdf"
        )
        assert doc_type == PDFType.FR
        assert family == Family.OD
        assert ouvrage_id == "OD-4070"

    def test_od_nc(self):
        doc_type, family, ouvrage_id = PDFClassifier.classify_by_filename(
            "EXE-GC-OD-NC-4080-B (note calcul OD2).pdf"
        )
        assert doc_type == PDFType.NC
        assert family == Family.OD
        assert ouvrage_id == "OD-4080"

    def test_invalid_doc_type(self):
        try:
            PDFClassifier.classify_by_filename("EXE-GC-OD-XX-4081-A.pdf")
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "Invalid doc_type" in str(e)

    def test_invalid_family(self):
        try:
            PDFClassifier.classify_by_filename("EXE-GC-XX-CO-4081-A.pdf")
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "Invalid family" in str(e)

    def test_filename_too_short(self):
        try:
            PDFClassifier.classify_by_filename("EXE-GC.pdf")
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "too short" in str(e)

    def test_only_co_fr_nc_valid(self):
        """Document type MUST be CO, FR, or NC - not OH/OD"""
        for valid in ["CO", "FR", "NC"]:
            doc_type, _, _ = PDFClassifier.classify_by_filename(
                f"EXE-GC-OH-{valid}-4000-A.pdf"
            )
            assert doc_type.value == valid

    def test_oh_od_are_family_not_doctype(self):
        """OH and OD are family, never document type"""
        for invalid in ["OH", "OD"]:
            try:
                PDFClassifier.classify_by_filename(
                    f"EXE-GC-OH-{invalid}-4000-A.pdf"
                )
                assert False, f"Should reject {invalid} as doc_type"
            except ValueError:
                pass


class TestParseFilename:
    """Test project_index.parse_filename"""

    def test_parse_valid(self):
        result = parse_filename("EXE-GC-OH-CO-4025-B (plan de coffrage OH1).pdf")
        assert result is not None
        assert result["family"] == Family.OH
        assert result["doc_type"] == PDFType.CO
        assert result["ouvrage_id"] == "OH1"
        assert result["logical_name"] == "OH1"

    def test_parse_with_bis(self):
        result = parse_filename("EXE-GC-OH-CO-4057-A(plan de coffrage OH8.bis).pdf")
        assert result is not None
        assert result["logical_name"] == "OH8.bis"
        assert result["ouvrage_id"] == "OH8.bis"

    def test_parse_od1_from_oh_family(self):
        """OD1 inside OH-family file should resolve to project OD1"""
        result = parse_filename("EXE-GC-OH-CO-4069-B (plan de coffrage OD1).pdf")
        assert result is not None
        assert result["ouvrage_id"] == "OD1"
        assert result["family"] == Family.OH

    def test_parse_invalid(self):
        result = parse_filename("random_file.pdf")
        assert result is None

    def test_parse_short(self):
        result = parse_filename("A-B.pdf")
        assert result is None


class TestOD1ProjectGrouping:
    """The three OD1 files must resolve to the SAME project."""

    def _make_doc(self, filename):
        doc_type, family, ouvrage_id = PDFClassifier.classify_by_filename(filename)
        return {
            "path": f"data/{filename}",
            "filename": filename,
            "doc_type": doc_type,
            "family": family,
            "ouvrage_id": ouvrage_id,
            "reference": f"{family.value}-{doc_type.value}-{ouvrage_id}",
            "pages": [],
            "metadata": {},
            "is_scanned": doc_type != PDFType.NC,
        }

    def test_od1_three_files_one_project(self):
        docs = [
            self._make_doc("EXE-GC-OH-CO-4069-B (plan de coffrage OD1).pdf"),
            self._make_doc("EXE-GC-OH-NC-4068-A (note calcul OD1).pdf"),
            self._make_doc("EXE-GC-OD-FR-4070-B(Plan de ferraillage OD1).pdf"),
        ]
        projects = build_project_index(docs)
        assert len(projects) == 1, f"Expected 1 project, got {len(projects)}: {list(projects.keys())}"
        assert "OD1" in projects
        p = projects["OD1"]
        assert p.has_co
        assert p.has_nc
        assert p.has_fr
        assert p.status == CompletenessStatus.COMPLETE

    def test_od1_not_split_by_family(self):
        """Must NOT create separate OH-OD1 and OD-OD1 projects."""
        docs = [
            self._make_doc("EXE-GC-OH-CO-4069-B (plan de coffrage OD1).pdf"),
            self._make_doc("EXE-GC-OH-NC-4068-A (note calcul OD1).pdf"),
            self._make_doc("EXE-GC-OD-FR-4070-B(Plan de ferraillage OD1).pdf"),
        ]
        projects = build_project_index(docs)
        for key in projects:
            assert "OH-OD1" not in key, f"Must not create OH-OD1: {key}"
            assert "OD-OD1" not in key, f"Must not create OD-OD1: {key}"


class TestBuildProjectIndex:
    """Test build_project_index"""

    def _make_doc(self, filename):
        doc_type, family, ouvrage_id = PDFClassifier.classify_by_filename(filename)
        return {
            "path": f"data/{filename}",
            "filename": filename,
            "doc_type": doc_type,
            "family": family,
            "ouvrage_id": ouvrage_id,
            "reference": f"{family.value}-{doc_type.value}-{ouvrage_id}",
            "pages": [],
            "metadata": {},
            "is_scanned": doc_type != PDFType.NC,
        }

    def test_complete_project(self):
        docs = [
            self._make_doc("EXE-GC-OH-CO-4021-B (plan de coffrage OH1.1).pdf"),
            self._make_doc("EXE-GC-OH-NC-4020-B (note calcul OH1.1).pdf"),
            self._make_doc("EXE-GC-OH-FR-4022-B (plan de ferraillage OH1.1).pdf"),
        ]
        projects = build_project_index(docs)
        assert len(projects) == 1
        p = projects["OH1.1"]
        assert p.has_co
        assert p.has_nc
        assert p.has_fr
        assert p.status == CompletenessStatus.COMPLETE

    def test_partial_project(self):
        docs = [
            self._make_doc("EXE-GC-OH-NC-4088-C (note calcul OH13).pdf"),
        ]
        projects = build_project_index(docs)
        assert len(projects) == 1
        p = projects["OH13"]
        assert not p.has_co
        assert p.has_nc
        assert not p.has_fr
        assert p.status == CompletenessStatus.PARTIAL

    def test_multiple_projects(self):
        docs = [
            self._make_doc("EXE-GC-OH-CO-4021-B (plan de coffrage OH1.1).pdf"),
            self._make_doc("EXE-GC-OH-NC-4020-B (note calcul OH1.1).pdf"),
            self._make_doc("EXE-GC-OH-FR-4022-B (plan de ferraillage OH1.1).pdf"),
            self._make_doc("EXE-GC-OH-CO-4025-B (plan de coffrage OH1).pdf"),
            self._make_doc("EXE-GC-OH-NC-4024-B (note calcul OH1).pdf"),
            self._make_doc("EXE-GC-OH-FR-4026-A(Ferraillage OH1).pdf"),
        ]
        projects = build_project_index(docs)
        assert len(projects) == 2
        assert "OH1.1" in projects
        assert "OH1" in projects
        assert projects["OH1.1"].status == CompletenessStatus.COMPLETE
        assert projects["OH1"].status == CompletenessStatus.COMPLETE

    def test_no_duplicate_assignments(self):
        docs = [
            self._make_doc("EXE-GC-OH-CO-4025-B (plan de coffrage OH1).pdf"),
            self._make_doc("EXE-GC-OH-CO-4025-C (plan de coffrage OH1).pdf"),
        ]
        projects = build_project_index(docs)
        assert len(projects) == 1
        p = projects["OH1"]
        assert p.co_doc["filename"] == "EXE-GC-OH-CO-4025-B (plan de coffrage OH1).pdf"

    def test_never_select_nc_0(self):
        """Each project gets its own NC, never blindly pick nc_data_list[0]"""
        docs = [
            self._make_doc("EXE-GC-OH-CO-4021-B (plan de coffrage OH1.1).pdf"),
            self._make_doc("EXE-GC-OH-NC-4020-B (note calcul OH1.1).pdf"),
            self._make_doc("EXE-GC-OH-FR-4022-B (plan de ferraillage OH1.1).pdf"),
            self._make_doc("EXE-GC-OH-CO-4029-B (plan de coffrage OH2).pdf"),
            self._make_doc("EXE-GC-OH-NC-4028-A (note calcul OH2).pdf"),
            self._make_doc("EXE-GC-OH-FR-4030-B (plan de ferraillage OH2).pdf"),
        ]
        projects = build_project_index(docs)
        assert len(projects) == 2
        assert projects["OH1.1"].nc_doc["filename"].startswith("EXE-GC-OH-NC-4020")
        assert projects["OH2"].nc_doc["filename"].startswith("EXE-GC-OH-NC-4028")

    def test_mixed_od_oh(self):
        docs = [
            self._make_doc("EXE-GC-OD-CO-4081-A (plan de coffrage OD2).pdf"),
            self._make_doc("EXE-GC-OD-NC-4080-B (note calcul OD2).pdf"),
            self._make_doc("EXE-GC-OD-FR-4082-A(Plan de ferraillage OD2).pdf"),
        ]
        projects = build_project_index(docs)
        assert len(projects) == 1
        p = projects["OD2"]
        assert p.status == CompletenessStatus.COMPLETE
        assert p.family == Family.OD

    def test_deterministic_output(self):
        docs = [
            self._make_doc("EXE-GC-OH-CO-4025-B (plan de coffrage OH1).pdf"),
            self._make_doc("EXE-GC-OH-NC-4024-B (note calcul OH1).pdf"),
        ]
        p1 = build_project_index(docs)
        p2 = build_project_index(docs)
        assert list(p1.keys()) == list(p2.keys())


def run_tests():
    """Run all tests and print results."""
    test_classes = [
        TestFilenameClassification,
        TestParseFilename,
        TestOD1ProjectGrouping,
        TestBuildProjectIndex,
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
