"""
test_engineering_design.py - Phase 1 engineering-driven design tests.

Covers:
- symbol-font text normalization (tau/equals glyphs)
- OH1.1 engineering value extraction (Qmax, tau_u, tau_lim, As_min,
  per-section As_required) with provenance
- catalogue-based flexural selection independent of historical data
- same-unit-basis verification (cm2/m vs cm2/m)
- shear verification reproducing the NC result
- design_satisfied semantics (section-wise, never total-vs-per-metre)
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.textnorm import normalize_symbol_font
from src.extractor import NCExtractor, ProjectExtractor
from src.dataset_index import build_dataset_index
from src.schema import (
    ProjectData, Geometry, Materials, Calculations, SectionRequirement,
)
from src.flexural_design import (
    area_cm2_per_m, verify_steel_area, select_reinforcement,
    size_flexural_reinforcement, size_sections,
    BAR_DIAMETERS_MM, SPACINGS_M,
    CATALOG_PROVENANCE,
)
from src.agent import CivilAgent


# ---------------------------------------------------------------------------
# Glyph normalization
# ---------------------------------------------------------------------------

class TestSymbolFontNormalization(unittest.TestCase):
    """OH1.1 NC uses Symbol-font private-use glyphs for tau and equals."""

    RAW = "\uf074 u max\uf020\uf03d\uf0200,94 Mpa"

    def test_tau_glyph_normalized(self):
        self.assertIn("τ", normalize_symbol_font(self.RAW))
        self.assertNotIn("\uf074", normalize_symbol_font(self.RAW))

    def test_equals_and_space_normalized(self):
        normalized = normalize_symbol_font(self.RAW)
        self.assertNotIn("\uf03d", normalized)
        self.assertNotIn("\uf020", normalized)
        self.assertIn("=", normalized)

    def test_sigma_glyph_normalized(self):
        # 'Pour fc28 =25 Mpa \uf073s = 250,0 Mpa (aciers HA)'
        text = "Pour fc28 =25 Mpa \uf073s = 250,0 Mpa (aciers HA)"
        self.assertIn("σs", normalize_symbol_font(text))

    def test_plain_ascii_untouched(self):
        self.assertEqual(normalize_symbol_font("HA8 20cm"), "HA8 20cm")

    def test_extraction_reads_glyph_lines(self):
        """tau_u_max_mpa must be found in a glyph-encoded line."""
        doc = {"pages": [{
            "page_num": 8,
            "text": "est : \uf074 u max\uf020\uf03d\uf0200,94 Mpa\nsuite",
        }]}
        calcs = NCExtractor().extract_calculations(doc)
        self.assertAlmostEqual(calcs.tau_u_max_mpa, 0.94)


# ---------------------------------------------------------------------------
# Real OH1.1 document extraction (module-level, loaded once)
# ---------------------------------------------------------------------------

_PROJECT = None


def get_project():
    global _PROJECT
    if _PROJECT is None:
        records = build_dataset_index("./data")
        rec = next(r for r in records if r["project_id"] == "OH1.1")
        _PROJECT = ProjectExtractor().extract_project("OH1.1", rec)
    return _PROJECT


class TestOH11EngineeringExtraction(unittest.TestCase):
    """Requirement 11 assertions against the real OH1.1 Note de Calcul."""

    @classmethod
    def setUpClass(cls):
        cls.project = get_project()
        cls.mat = cls.project.materials
        cls.calcs = cls.project.calculations

    def test_fc28_is_25(self):
        self.assertEqual(self.mat.fc28, 25.0)

    def test_fe_is_500_not_the_sls_stress(self):
        # fe=500; the 250 MPa SLS admissible stress must not leak into fe.
        self.assertEqual(self.mat.fe, 500.0)

    def test_qmax_extracted_in_t_ml(self):
        self.assertAlmostEqual(self.calcs.qmax_t_ml, 19.16)

    def test_qmax_converted_to_kn_m(self):
        self.assertAlmostEqual(self.calcs.qmax_kn_m, 19.16 * 9.81, delta=0.01)

    def test_tau_u_max_is_094(self):
        self.assertAlmostEqual(self.calcs.tau_u_max_mpa, 0.94)

    def test_tau_lim_is_117(self):
        self.assertAlmostEqual(self.calcs.tau_lim_mpa, 1.17)

    def test_as_min_nc_is_197(self):
        self.assertAlmostEqual(self.calcs.as_min_nc_cm2_m, 1.97)

    def test_as_required_per_section_values(self):
        demands = sorted(
            s.as_required_cm2_m for s in self.calcs.as_required_by_section
        )
        expected = sorted([6.80, 4.42, 11.09, 7.46, 3.82, 11.26, 2.45, 1.97, 1.97])
        for got, exp in zip(demands, expected):
            self.assertAlmostEqual(got, exp, places=2)

    def test_every_engineering_value_has_provenance(self):
        prov = self.calcs.provenance or {}
        for field in ("qmax", "tau_u_max_mpa", "tau_lim_mpa",
                      "as_min_nc_cm2_m"):
            self.assertIn(field, prov, f"{field} lacks provenance")
            self.assertIsNotNone(prov[field].get("page"))
            self.assertTrue(prov[field].get("source_text"))

    def test_sections_carry_source_page_and_text(self):
        for s in self.calcs.as_required_by_section:
            self.assertEqual(s.source_page, 8)
            self.assertTrue(s.source_text)

    def test_adopted_solution_carried_as_reference_only(self):
        for s in self.calcs.as_required_by_section:
            self.assertIsNotNone(s.historical_adopted_ferraillage)


# ---------------------------------------------------------------------------
# Flexural sizing - catalogue driven, historical-free
# ---------------------------------------------------------------------------

class TestCatalogueSelection(unittest.TestCase):

    def test_area_formula(self):
        # HA12 @ 0.20 m -> 5.65 cm2/m
        self.assertAlmostEqual(area_cm2_per_m(12, 0.20), 5.65, places=2)
        # HA8 @ 0.25 -> 2.011 cm2/m
        self.assertAlmostEqual(area_cm2_per_m(8, 0.25), 2.011, places=2)

    def test_selection_comes_from_catalogue_only(self):
        result = select_reinforcement(11.26, 1.97)
        self.assertEqual(result["status"], "selected")
        self.assertIn(result["diameter_mm"], BAR_DIAMETERS_MM)
        self.assertIn(result["spacing_m"], SPACINGS_M)
        self.assertEqual(
            result["catalogue_provenance"]["kind"], "assumption"
        )

    def test_minimal_overprovision_rule(self):
        result = select_reinforcement(11.26, None)
        self.assertAlmostEqual(result["provided_cm2_m"], 11.31, places=2)  # HA12@0.10
        self.assertGreaterEqual(result["provided_cm2_m"], 11.26)

    def test_as_min_governs_when_larger_than_demand(self):
        result = select_reinforcement(1.0, 1.97)
        self.assertAlmostEqual(result["provided_cm2_m"], 2.011, places=3)

    def test_no_feasible_combination_reported_honestly(self):
        result = select_reinforcement(1000.0, None)
        self.assertEqual(result["status"], "no_feasible_combination")

    def test_missing_requirement_not_evaluated(self):
        result = select_reinforcement(None, None)
        self.assertEqual(result["status"], "not_evaluated")


class TestSameBasisVerification(unittest.TestCase):
    """Requirement 5 + 11: identical unit basis, two separate checks."""

    def test_unit_basis_declared(self):
        v = verify_steel_area(6.0, 4.42, 1.97)
        self.assertEqual(v["unit_basis"], "cm2_per_metre_width")

    def test_pass_when_both_satisfied(self):
        v = verify_steel_area(7.54, 6.80, 1.97)
        self.assertEqual(v["checks"]["vs_required"]["status"], "PASS")
        self.assertEqual(v["checks"]["vs_min"]["status"], "PASS")
        self.assertTrue(v["satisfied"])

    def test_fail_against_required_even_above_min(self):
        # provided above As_min but below As_required -> FAIL, no excuse.
        v = verify_steel_area(3.0, 6.80, 1.97)
        self.assertEqual(v["checks"]["vs_required"]["status"], "FAIL")
        self.assertEqual(v["checks"]["vs_min"]["status"], "PASS")
        self.assertFalse(v["satisfied"])

    def test_missing_requirement_never_silent_pass(self):
        v = verify_steel_area(3.0, None, 1.97)
        self.assertEqual(v["checks"]["vs_required"]["status"],
                         "not_evaluated")
        self.assertFalse(v["satisfied"])

    def test_result_dict_reports_same_units_for_both_sides(self):
        r = size_flexural_reinforcement(
            section_identifier="TEST-A",
            required_as_cm2_m=4.42,
            as_min_cm2_m=1.97,
        )
        d = r.to_dict()
        req = d["extracted_input"]["as_required_cm2_m"]
        prov = d["provided_reinforcement"]["as_provided_cm2_m"]
        self.assertIsInstance(req, float)
        self.assertIsInstance(prov, float)
        # both are cm2/m by construction of area_cm2_per_m
        self.assertAlmostEqual(
            prov,
            area_cm2_per_m(d["design_decision"]["diameter_mm"],
                           d["design_decision"]["spacing_m"]),
            places=3,
        )


class TestHistoricalNotSizingInput(unittest.TestCase):
    """Requirement 8/11: adopted table never feeds the sizing algorithm."""

    def test_selected_diameter_independent_of_adopted(self):
        # Adopted solution was HA12@0.20 (=5.65 cm2/m < 6.80 demand!).
        # The selector must pick from the catalogue by its own rule.
        r = size_flexural_reinforcement(
            section_identifier="TEST-I",
            required_as_cm2_m=6.80,
            as_min_cm2_m=1.97,
            historical_adopted_ferraillage="HA10+HA10 renfort 20cm",
        )
        sel = r.provenance["design"]
        self.assertNotEqual(
            (sel["diameter_mm"], sel["spacing_m"]), (12, 0.20),
            "selector reproduced the adopted historical combination"
        )
        # ...while still satisfying the demand on its own terms
        self.assertGreaterEqual(r.provided_cm2_m, 6.80)

    def test_adopted_value_stays_in_reference_field(self):
        r = size_flexural_reinforcement(
            section_identifier="TEST-I",
            required_as_cm2_m=6.80,
            as_min_cm2_m=1.97,
            historical_adopted_ferraillage="HA10+HA10 renfort 20cm",
        )
        self.assertEqual(
            r.historical_adopted_ferraillage, "HA10+HA10 renfort 20cm"
        )


# ---------------------------------------------------------------------------
# Agent-level: shear check + design_satisfied semantics
# ---------------------------------------------------------------------------

def _synthetic_project(as_reqs=None, qmax_t_ml=19.16, tau_u=0.94,
                       tau_lim=1.17, as_min=1.97):
    project = ProjectData(project_id="SYN")
    project.geometry = Geometry(largeur=1.5, hauteur=1.5, epaisseur=0.25)
    project.materials = Materials(fc28=25.0, fe=500.0, enrobage=4.0)
    project.calculations = Calculations(
        qmax_t_ml=qmax_t_ml,
        qmax_kn_m=round(qmax_t_ml * 9.81, 2) if qmax_t_ml is not None else None,
        tau_u_max_mpa=tau_u,
        tau_lim_mpa=tau_lim,
        as_min_nc_cm2_m=as_min,
        as_required_by_section=[
            SectionRequirement(part=p, section=sid, position=pos,
                               as_required_cm2_m=a, source_page=8,
                               source_text=f"Section ({sid}) {a}")
            for sid, p, pos, a in (as_reqs or [
                ("A", "traverse", "supérieure", 4.42),
                ("I", None, "inférieure", 6.80),
                ("M", "piédroits", "intérieure", 1.97),
            ])
        ],
    )
    return project


class TestShearVerification(unittest.TestCase):

    def setUp(self):
        self.agent = CivilAgent(data_dir="./data",
                                output_dir="./output/_test_eng")
        self.project = _synthetic_project()

    def test_shear_check_passes_like_nc(self):
        results = size_sections(
            self.project.calculations.as_required_by_section, 1.97,
            h_m=0.25, cover_m=0.04, fc28_mpa=25.0, fe_mpa=500.0,
        )
        shear = self.agent._compute_shear_check(self.project, results)
        self.assertEqual(shear["verdict"], "PASS")
        self.assertIs(shear["shear_reinforcement_required"], False)

    def test_recomputed_tau_u_close_to_nc_value(self):
        results = size_sections(
            self.project.calculations.as_required_by_section, 1.97,
            h_m=0.25, cover_m=0.04,
        )
        shear = self.agent._compute_shear_check(self.project, results)
        recompute = next(c for c in shear["checks"]
                         if c["check"] == "recomputed_tau_u <= tau_lim")
        # d = 0.25 - 0.04 - 0.006 = 0.204 -> ~0.92 MPa (NC says 0.94)
        self.assertAlmostEqual(recompute["tau_u_recomputed_mpa"], 0.92,
                               delta=0.02)
        self.assertTrue(abs(recompute["tau_u_recomputed_mpa"] - 0.94) < 0.05)

    def test_shear_fail_detected(self):
        project = _synthetic_project(tau_u=1.50, tau_lim=1.17)
        results = size_segments_safe(project)
        shear = self.agent._compute_shear_check(project, results)
        extracted = next(c for c in shear["checks"]
                         if c["check"] == "extracted_tau_u <= extracted_tau_lim")
        self.assertFalse(extracted["pass"])
        self.assertEqual(shear["verdict"], "FAIL")
        self.assertIs(shear["shear_reinforcement_required"], True)

    def test_no_data_verdict_not_extracted(self):
        project = _synthetic_project(qmax_t_ml=None, tau_u=None,
                                     tau_lim=None)
        results = []
        shear = self.agent._compute_shear_check(project, results)
        self.assertEqual(shear["verdict"], "NOT_EXTRACTED")


def size_segments_safe(project):
    """size_sections with defaults matching synthetic geometry."""
    return size_sections(
        project.calculations.as_required_by_section, 1.97,
        h_m=0.25, cover_m=0.04,
    )


class TestDesignSatisfiedSemantics(unittest.TestCase):
    """Requirement 10/11: section-wise basis; totals can never fake a pass."""

    def setUp(self):
        self.agent = CivilAgent(data_dir="./data",
                                output_dir="./output/_test_eng")

    def test_full_synthetic_design_passes(self):
        project = _synthetic_project()
        calc_report = self.agent._run_calculations(project)
        schedule, eng = self.agent._design_reinforcement(project, calc_report)
        self.assertTrue(schedule["summary"]["all_sections_verified"])
        self.assertEqual(schedule["summary"]["shear_verdict"], "PASS")
        self.assertTrue(schedule["summary"]["design_satisfied"])
        self.assertEqual(schedule["verification_basis"],
                         "section_wise_per_metre")

    def test_failing_section_blocks_design_satisfied(self):
        # One impossible demand (> any catalogue combo) -> FAIL -> overall
        # design_satisfied False, regardless of how much steel other
        # sections carry (the old total-area shortcut is gone).
        project = _synthetic_project(as_reqs=[
            ("A", "traverse", "supérieure", 4.42),
            ("X", "radier", "inférieure", 99999.0),
        ])
        calc_report = self.agent._run_calculations(project)
        schedule, eng = self.agent._design_reinforcement(project, calc_report)
        summary = schedule["summary"]
        self.assertFalse(summary["all_sections_verified"])
        self.assertFalse(summary["design_satisfied"])

    def test_summary_has_no_total_based_gate(self):
        project = _synthetic_project()
        calc_report = self.agent._run_calculations(project)
        schedule, eng = self.agent._design_reinforcement(project, calc_report)
        summary = schedule["summary"]
        # The removed pathway's keys must not resurface.
        for banned in ("total_bars", "total_area_cm2"):
            self.assertNotIn(banned, summary)

    def test_zones_expressed_per_metre_run(self):
        project = _synthetic_project()
        calc_report = self.agent._run_calculations(project)
        schedule, eng = self.agent._design_reinforcement(project, calc_report)
        for z in schedule["zones"]:
            self.assertEqual(z["quantity_basis"], "per_metre_run")
            self.assertIn("bars_per_ml", z)
            self.assertIn("weight_kg_per_ml", z)
            self.assertNotIn("weight_kg", z)


class TestZoneMapping(unittest.TestCase):

    def test_position_tokens(self):
        f = CivilAgent._zone_for_position
        self.assertEqual(f("supérieure"), "SUP")
        self.assertEqual(f("inférieure"), "INF")
        self.assertEqual(f("intérieure"), "LAT")
        self.assertEqual(f("extérieure"), "LAT")

    def test_piedroit_without_position_maps_to_lat(self):
        f = CivilAgent._zone_for_position
        self.assertEqual(f(None, "piédroits"), "LAT")
        self.assertEqual(f(None, "piedroits"), "LAT")

    def test_unknown_stays_unknown(self):
        self.assertIsNone(CivilAgent._zone_for_position(None, None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
