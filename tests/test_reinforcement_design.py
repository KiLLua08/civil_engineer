"""
test_reinforcement_design.py - Tests for NC-sourced reinforcement design,
steel classification fix, ferraillage table parsing, and the automated
generated-vs-historical comparison report.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.engineering_calc import BAEL91
from src.extractor import NCExtractor, ProjectExtractor
from src.schema import (
    ExtractedDocument,
    ProjectData,
    Reinforcement,
    ReinforcementBar,
)
from src.agent import CivilAgent


TABLE_ROWS = [
    "Section (I) 6,80 Inférieure HA10+HA10 renfort 20cm",
    "Traverse Section (A) 4,42 Supérieure HA12 20cm",
    "Section (B) 11,09 Supérieure HA 12+HA12 renfort 20cm",
    "Section (K) 7,46 Supérieure HA12+HA10renfort 20cm",
    "Radier Section (C) 3,82 Inférieure HA12 20cm",
    "Section (D) 11,26 Inférieure HA 12+HA12 renfort 20cm",
    "Section (B) 2,45 HA8 20cm",
    "Piédroits Section (D) 1,97 HA8 20cm",
    "Section (M) 1,97 Intérieure HA8 20cm",
]

TABLE_DOC = {"pages": [{"page_num": 8, "text": "\n".join(TABLE_ROWS)}]}


class TestSteelClass(unittest.TestCase):
    """fe=250 must classify as Fe E 250, not a Eurocode label."""

    def test_fe_250_is_fe_e_250(self):
        self.assertEqual(BAEL91.steel_class(250.0), "Fe E 250")

    def test_fe_235_is_fe_e_235(self):
        # 'Acier Doux Fe E24 f e = 235 Mpa' in the NC.
        self.assertEqual(BAEL91.steel_class(235.0), "Fe E 235")

    def test_fe_400_is_fe_e_400(self):
        self.assertEqual(BAEL91.steel_class(400.0), "Fe E 400")

    def test_fe_500_is_fe_e_500(self):
        # 'Acier Haute Adhérence Fe E50 f e = 500 Mpa' in the NC.
        self.assertEqual(BAEL91.steel_class(500.0), "Fe E 500")

    def test_below_documented_grades_unknown(self):
        self.assertEqual(BAEL91.steel_class(100.0), "Unknown")


class TestFerraillageTableParsing(unittest.TestCase):
    """NC 'Ferraillage principal' table rows parse into structured zones."""

    def setUp(self):
        self.zones = NCExtractor().extract_reinforcement_table(TABLE_DOC)

    def test_all_nine_rows_parsed(self):
        self.assertEqual(len(self.zones), 9)

    def test_diameters_extracted(self):
        by_section = {z["section"]: z for z in self.zones}
        self.assertEqual(by_section["A"]["diameters_mm"], [12])
        self.assertEqual(sorted(by_section["K"]["diameters_mm"]), [10, 12])
        self.assertEqual(by_section["M"]["diameter_mm"], 8)

    def test_spacing_converted_to_meters(self):
        for z in self.zones:
            self.assertAlmostEqual(z["spacing_m"], 0.2)

    def test_positions_extracted(self):
        by_section = {z["section"]: z for z in self.zones}
        self.assertEqual(by_section["I"]["position"], "inférieure")
        self.assertEqual(by_section["A"]["position"], "supérieure")

    def test_part_labels(self):
        parts = {(z["part"], z["section"]) for z in self.zones}
        self.assertIn(("traverse", "A"), parts)
        self.assertIn(("radier", "C"), parts)

    def test_as_required_parsed_french_decimal(self):
        by_section = {z["section"]: z for z in self.zones}
        self.assertAlmostEqual(by_section["I"]["as_required_cm2_m"], 6.80)


class TestNoLazyClassRegexTrap(unittest.TestCase):
    """
    Regression guard: this Python build mis-evaluates lazy quantified
    character classes followed by optionals (verified on CPython 3.13.7).
    Single-bar rows without 'renfort' must still match.
    """

    def test_single_bar_no_renfort_matches(self):
        m = NCExtractor.FERRAILAGE_ROW_PATTERN.search(
            "Radier Section (C) 3,82 Inférieure HA12 20cm"
        )
        self.assertIsNotNone(m)
        self.assertEqual(m.group("spacing"), "20")
        self.assertEqual(m.group("spacing_unit"), "cm")

    def test_ha8_row_matches(self):
        m = NCExtractor.FERRAILAGE_ROW_PATTERN.search(
            "Piédroits Section (D) 1,97 HA8 20cm"
        )
        self.assertIsNotNone(m)
        self.assertEqual(m.group("ferraillage"), "HA8")


class TestMaterialsExtractionFePriority(unittest.TestCase):
    """The stress-limit line '= 250,0 Mpa (aciers HA)' must NOT shadow
    the actual yield strength line 'Fe E50 f e = 500 Mpa'."""

    DOC = {
        "pages": [
            {
                "page_num": 2,
                "text": (
                    "fc 28 = 25 Mpa ft 28=2,1 Mpa\n"
                    "Acier Haute Adhérence Fe E50 f e = 500 Mpa = 1,6\n"
                    "Acier Doux Fe E24 f e = 235 Mpa = 1\n"
                    "Pour f = 25 MPa = 250,0 Mpa (aciers HA).\n"
                    "Enrobage = 4 cm"
                ),
            },
            {"page_num": 8, "text": "\n".join(TABLE_ROWS)},
        ],
    }

    def setUp(self):
        self.materials = NCExtractor().extract_materials(self.DOC)

    def test_fe_extracts_yield_strength_500(self):
        self.assertEqual(self.materials.fe, 500.0)

    def test_fc28_extracted(self):
        self.assertEqual(self.materials.fc28, 25.0)

    def test_enrobage_extracted(self):
        self.assertEqual(self.materials.enrobage, 4.0)


class TestNoGlobalDesignParameters(unittest.TestCase):
    """
    Phase 1 (audit req. 9): global 'dominant diameter/spacing' derived from
    the historical NC table was REMOVED - it must never become a design
    parameter. Section demands live on calculations.as_required_by_section.
    """

    def setUp(self):
        class FakeExtractor(ProjectExtractor):
            def _load_doc(self, pdf_path):
                if pdf_path.endswith("_nc.pdf"):
                    return dict(TABLE_DOC)
                return None

        self.project = FakeExtractor().extract_project(
            "T1",
            {
                "co_path": "fake_co.pdf",
                "nc_path": "fake_nc.pdf",
                "fr_path": None,
                "family": "OH",
                "status": "DEVELOPMENT",
            },
        )

    def test_materials_carry_no_global_bar_parameters(self):
        self.assertFalse(
            hasattr(self.project.materials, "rebar_diameter_mm"),
            "Materials must not carry a global rebar diameter placeholder",
        )
        self.assertFalse(
            hasattr(self.project.materials, "spacing_m"),
            "Materials must not carry a global spacing placeholder",
        )

    def test_section_demands_extracted_instead(self):
        demands = self.project.calculations.as_required_by_section
        self.assertEqual(len(demands), 9)
        by_key = {(d.section, d.position) for d in demands}
        self.assertIn(("A", "supérieure"), by_key)
        self.assertIn(("D", "inférieure"), by_key)

    def test_adopted_ferraillage_flagged_historical(self):
        demands = self.project.calculations.as_required_by_section
        for d in demands:
            self.assertIsNotNone(d.historical_adopted_ferraillage)

    def test_missing_fields_include_geometry(self):
        self.assertIn("geometry.largeur", self.project.missing_fields)


class TestComparisonReport(unittest.TestCase):
    """Automated generated-vs-historical structural comparison."""

    def _agent(self):
        return CivilAgent(data_dir="./data", output_dir="./output/_test_cmp")

    @staticmethod
    def _zone(zone_id, diameter, count, length):
        return {
            "zone_id": zone_id,
            "position": zone_id,
            "bar_diameter_mm": diameter,
            "bar_count": count,
            "bar_length_m": length,
            "spacing_m": 0.2,
            "area_cm2": 1.13,
            "weight_kg": 1.4,
            "source": "x",
        }

    def _schedule(self):
        return {
            "project_id": "TX",
            "zones": [
                self._zone("SUP", 12, 11, 1.58),
                self._zone("INF", 12, 11, 1.58),
                self._zone("LAT", 8, 9, 1.5),
            ],
            "summary": {
                "sections_evaluated": 3,
                "all_sections_verified": True,
                "shear_verdict": "PASS",
                "design_satisfied": True,
                "concrete_class": "C25/30",
                "steel_class": "Fe E 500",
            },
        }

    def test_no_historical_fr(self):
        project_data = ProjectData(project_id="TX")
        result = self._agent()._validate_against_historical(
            project_data, self._schedule(), {}, {}
        )
        self.assertEqual(result["status"], "no_historical_fr")

    def test_scanned_fr_reports_generated_summary(self):
        project_data = ProjectData(project_id="TX")
        project_data.fr_extracted = ExtractedDocument(is_scanned=True)
        result = self._agent()._validate_against_historical(
            project_data, self._schedule(), {}, {"fr_file": "x.pdf"}
        )
        self.assertEqual(result["status"], "scanned_fr_not_comparable")
        self.assertIn("generated_schedule_summary", result["comparison"])

    def test_text_fr_spacing_and_diameter_sets_compared(self):
        bars = [ReinforcementBar(diameter=12, spacing=0.2, source_page=1)
                for _ in range(22)]
        bars += [
            ReinforcementBar(diameter=8, spacing=0.2, source_page=1)
            for _ in range(9)
        ]
        project_data = ProjectData(project_id="TX")
        project_data.fr_extracted = ExtractedDocument(is_scanned=False)
        project_data.reinforcement = Reinforcement(bars=bars)

        result = self._agent()._validate_against_historical(
            project_data, self._schedule(), {}, {"fr_file": "x.pdf"}
        )

        self.assertEqual(result["status"], "compared")
        cmp = result["comparison"]
        # Absolute (FR) vs per-metre (generated) counts are NEVER compared.
        self.assertIn("not_evaluated", cmp["per_diameter"][0]["count_comparison"])
        self.assertTrue(cmp["diameter_set_match"])
        per_dia = {p["diameter_mm"]: p for p in cmp["per_diameter"]}
        self.assertTrue(per_dia[8]["spacing_match"])
        self.assertTrue(per_dia[12]["spacing_match"])

    def test_text_fr_mismatch_detected(self):
        bars = [ReinforcementBar(diameter=12, spacing=0.2, source_page=1)
                for _ in range(30)]
        project_data = ProjectData(project_id="TX")
        project_data.fr_extracted = ExtractedDocument(is_scanned=False)
        project_data.reinforcement = Reinforcement(bars=bars)

        result = self._agent()._validate_against_historical(
            project_data, self._schedule(), {}, {"fr_file": "x.pdf"}
        )

        self.assertEqual(result["status"], "compared")
        cmp = result["comparison"]
        self.assertFalse(cmp["diameter_set_match"])
        self.assertNotIn(8, cmp["diameters_in_historical"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
