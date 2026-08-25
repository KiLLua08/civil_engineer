"""
test_moment_driven_design.py - Phase 2 tests for moment-driven design chain.

Tests cover:
  - As calculation from SLS moment (ELS fissuration préjudiciable)
  - As calculation from ELU moment (BAEL91 pivot method)
  - Envelope reconstruction from elementary × combinations
  - Envelope comparison (reconstructed vs NC)
  - Section design chain (moment → As → verification)
  - Discrepancy classification
  - OH1.1 real-document chain (integration)
"""
import math
import pytest
from src.moment_chain import (
    compute_depth, as_from_ms_els, as_from_mu_elu,
    reconstruct_els_envelope, compare_envelopes,
    classify_discrepancy, design_section_chain, build_all_section_chains,
    SECTION_DESIGN_MAP, SECTION_LABELS,
    SIGMA_S_ADM_ELS, TOLERANCE_ABS_CM2_M, TOLERANCE_REL_PCT,
)
from src.schema import (
    ElementaryLoadCase, CombinationCoefficient, ActionsExtraction,
)


# ---------------------------------------------------------------------------
# Depth calculation
# ---------------------------------------------------------------------------
class TestDepthCalculation:
    def test_depth_basic(self):
        d = compute_depth(e_m=0.25, cover_m=0.04, phi_mm=12)
        assert abs(d - 0.204) < 1e-6

    def test_depth_different_phi(self):
        d = compute_depth(e_m=0.25, cover_m=0.04, phi_mm=16)
        assert abs(d - 0.202) < 1e-6


# ---------------------------------------------------------------------------
# As from SLS moment (ELS fissuration préjudiciable)
# ---------------------------------------------------------------------------
class TestAsFromMsELS:
    def test_basic(self):
        # Ms=31.6 kN.m/m, d=0.204, z=0.9*0.204=0.1836
        # As = 31.6e6 / (250 * 183.6) = 688 mm² = 6.88 cm²
        as_cm2 = as_from_ms_els(31.6, 0.204, z_ratio=0.9)
        assert abs(as_cm2 - 6.88) < 0.05

    def test_zero_moment(self):
        assert as_from_ms_els(0.0, 0.204) == 0.0

    def test_large_moment(self):
        # Ms=50 kN.m/m → As ≈ 10.9 cm²
        as_cm2 = as_from_ms_els(50.0, 0.204)
        assert 10.5 < as_cm2 < 11.5

    def test_negative_moment_treated_as_abs(self):
        as_pos = as_from_ms_els(31.6, 0.204)
        as_neg = as_from_ms_els(-31.6, 0.204)
        assert as_pos == as_neg

    def test_formula_correctness(self):
        # Direct formula check: As = M / (σs × z)
        M = 20.0  # kN.m/m
        d = 0.204
        z = 0.9 * d
        expected = M * 1000.0 / (250.0 * 1e6 * z) * 1e4  # → cm²
        result = as_from_ms_els(M, d)
        assert abs(result - expected) < 0.01


# ---------------------------------------------------------------------------
# As from ELU moment (BAEL91 pivot method)
# ---------------------------------------------------------------------------
class TestAsFromMuELU:
    def test_basic_elu(self):
        # Mu=40 kN.m/m, b=1m, d=0.204, fc28=25
        res = as_from_mu_elu(40.0, 1.0, 0.204, 25.0)
        assert res["status"] == "designed"
        assert res["as_cm2_m"] is not None
        assert res["as_cm2_m"] > 0
        assert res["mu_norm"] < 0.5  # not exceeding balanced

    def test_exceeds_balanced(self):
        # Very large moment: 500 kN.m/m on a 250mm slab exceeds mu_lim
        res = as_from_mu_elu(500.0, 1.0, 0.204, 25.0)
        assert res["status"] == "exceeds_balanced"
        assert res["as_cm2_m"] is None

    def test_zero_moment(self):
        res = as_from_mu_elu(0.0, 1.0, 0.204, 25.0)
        assert res["status"] == "no_moment"

    def test_elu_as_reasonable(self):
        M = 30.0
        d = 0.204
        as_els = as_from_ms_els(M, d)
        as_elu = as_from_mu_elu(M, 1.0, d, 25.0)["as_cm2_m"]
        assert as_els > 0
        assert as_elu is not None
        assert as_elu > 0

    def test_parameters_traceable(self):
        res = as_from_mu_elu(40.0, 1.0, 0.204, 25.0)
        assert "fbu_mpa" in res
        assert "fyd_mpa" in res
        assert "alpha" in res
        assert "z_m" in res
        assert res["fyd_mpa"] == pytest.approx(500 / 1.15, abs=0.1)


# ---------------------------------------------------------------------------
# Envelope reconstruction
# ---------------------------------------------------------------------------
class TestEnvelopeReconstruction:
    def _make_simple_case(self):
        """Two load cases, two sections, known coefficients."""
        ec1 = ElementaryLoadCase(
            case_id="G",
            category="permanent",
            moments_by_section={"A": 1.0, "B": -2.0},
        )
        ec2 = ElementaryLoadCase(
            case_id="Q",
            category="variable",
            moments_by_section={"A": 0.5, "B": -1.0},
        )
        c1 = CombinationCoefficient(
            combo_id="ELS 1",
            regime="ELS",
            factors={"G": 1.0, "Q": 1.2},
        )
        c2 = CombinationCoefficient(
            combo_id="ELS 2",
            regime="ELS",
            factors={"G": 1.0, "Q": 0.0},
        )
        return [ec1, ec2], [c1, c2]

    def test_reconstruction_correct(self):
        cases, combos = self._make_simple_case()
        env = reconstruct_els_envelope(cases, combos)
        # ELS1: A=1.0*1 + 0.5*1.2 = 1.6; B=1.0*(-2) + (-1)*1.2 = -3.2
        # ELS2: A=1.0*1 + 0 = 1.0; B=1.0*(-2) + 0 = -2.0
        assert env["A"]["pos"] == 1.6
        assert env["A"]["neg"] == 1.0
        assert env["B"]["pos"] == -2.0
        assert env["B"]["neg"] == -3.2

    def test_empty_cases(self):
        assert reconstruct_els_envelope([], []) == {}

    def test_single_combination(self):
        ec = ElementaryLoadCase(
            case_id="G",
            moments_by_section={"X": 5.0},
        )
        c = CombinationCoefficient(
            combo_id="ELS 1", factors={"G": 1.0}
        )
        env = reconstruct_els_envelope([ec], [c])
        assert env["X"]["pos"] == 5.0
        assert env["X"]["neg"] == 5.0


# ---------------------------------------------------------------------------
# Envelope comparison
# ---------------------------------------------------------------------------
class TestEnvelopeComparison:
    def test_perfect_match(self):
        nc = {"A": {"pos": 1.0, "neg": -2.0}}
        recon = {"A": {"pos": 1.0, "neg": -2.0}}
        result = compare_envelopes(recon, nc)
        assert result["summary"]["all_match"]

    def test_within_tolerance(self):
        nc = {"A": {"pos": 1.0, "neg": -2.0}}
        recon = {"A": {"pos": 1.01, "neg": -2.01}}
        result = compare_envelopes(recon, nc, tolerance_abs=0.02)
        assert result["summary"]["all_match"]

    def test_exceeds_tolerance(self):
        nc = {"A": {"pos": 1.0, "neg": -2.0}}
        recon = {"A": {"pos": 1.1, "neg": -2.1}}
        result = compare_envelopes(recon, nc, tolerance_abs=0.02)
        assert not result["summary"]["all_match"]
        assert not result["section_results"]["A"]["match"]


# ---------------------------------------------------------------------------
# Discrepancy classification
# ---------------------------------------------------------------------------
class TestDiscrepancyClassification:
    def test_match_within_tolerance(self):
        r = classify_discrepancy(6.88, 6.80, tolerance_abs=0.15, tolerance_rel=5.0)
        assert r["within_tolerance"]
        assert r["classification"] == "MATCH"

    def test_small_difference(self):
        r = classify_discrepancy(6.95, 6.80, tolerance_abs=0.15, tolerance_rel=5.0)
        # diff=0.15, rel=2.2% → within tolerance
        assert r["within_tolerance"]

    def test_nc_applied_as_min(self):
        r = classify_discrepancy(3.03, 1.97)
        assert r["classification"] == "NC_APPLIED_AS_MIN"

    def test_missing_values(self):
        r = classify_discrepancy(None, 6.80)
        assert r["classification"] == "not_computable"
        r2 = classify_discrepancy(6.80, None)
        assert r2["classification"] == "not_computable"


# ---------------------------------------------------------------------------
# Section design chain
# ---------------------------------------------------------------------------
class TestDesignSectionChain:
    def _make_envelope(self):
        return {
            "I": {"pos": 3.16, "neg": -0.23},
            "A": {"pos": 0.11, "neg": -2.08},
        }

    def test_section_I_positive_moment(self):
        env = self._make_envelope()
        chain = design_section_chain(
            section_label="I",
            element_part="traverse",
            nappe_position="inférieure",
            nc_envelope=env,
            e_m=0.25,
            cover_m=0.04,
            fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=6.80,
        )
        assert chain.moment_governing_kn_m is not None
        assert chain.moment_governing_kn_m > 0
        assert chain.as_required_calculated_cm2_m is not None
        assert abs(chain.as_required_calculated_cm2_m - 6.75) < 0.1
        assert chain.within_tolerance is True

    def test_section_A_negative_moment(self):
        env = self._make_envelope()
        chain = design_section_chain(
            section_label="A",
            element_part="traverse",
            nappe_position="supérieure",
            nc_envelope=env,
            e_m=0.25,
            cover_m=0.04,
            fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=4.42,
        )
        assert abs(chain.as_required_calculated_cm2_m - 4.45) < 0.1
        assert chain.within_tolerance is True

    def test_as_min_applied(self):
        env = {"X": {"pos": 0.5, "neg": -0.3}}
        chain = design_section_chain(
            section_label="X",
            element_part="wall",
            nappe_position=None,
            nc_envelope=env,
            e_m=0.25,
            cover_m=0.04,
            fc28_mpa=25.0,
            as_min_cm2_m=1.97,
        )
        # Small moment → As_calc < As_min → As_min governs
        assert chain.as_required_calculated_cm2_m < 1.97


# ---------------------------------------------------------------------------
# Real OH1.1 integration test
# ---------------------------------------------------------------------------
class TestOH11Chain:
    """Integration test using the actual OH1.1 NC data."""

    @pytest.fixture
    def oh11_envelope(self):
        """NC's ELS envelope from §II.4."""
        return {
            "A": {"pos": 0.11, "neg": -2.08},
            "E": {"pos": 0.11, "neg": -2.08},
            "C": {"pos": -0.18, "neg": -1.81},
            "F": {"pos": -0.18, "neg": -1.81},
            "B1": {"pos": -0.46, "neg": -5.04},
            "B2": {"pos": -0.46, "neg": -5.04},
            "B4": {"pos": 1.18, "neg": -1.18},
            "D6": {"pos": -0.61, "neg": -5.11},
            "D7": {"pos": -0.61, "neg": -5.11},
            "D4": {"pos": 0.62, "neg": -0.62},
            "I": {"pos": 3.16, "neg": -0.23},
            "J": {"pos": 3.16, "neg": -0.23},
            "K": {"pos": 3.45, "neg": 0.62},
            "L": {"pos": 3.45, "neg": 0.62},
            "M": {"pos": 0.57, "neg": -1.42},
            "N": {"pos": 0.57, "neg": -1.42},
        }

    @pytest.fixture
    def oh11_historical(self):
        return {
            ("traverse", "I"): {"as_cm2_m": 6.80, "part": "traverse"},
            ("traverse", "A"): {"as_cm2_m": 4.42, "part": "traverse"},
            ("traverse", "B"): {"as_cm2_m": 11.09, "part": "traverse"},
            ("traverse", "K"): {"as_cm2_m": 7.46, "part": "traverse"},
            ("radier", "C"): {"as_cm2_m": 3.82, "part": "radier"},
            ("radier", "D"): {"as_cm2_m": 11.26, "part": "radier"},
            ("piédroits", "B"): {"as_cm2_m": 2.45, "part": "piédroits"},
            ("piédroits", "D"): {"as_cm2_m": 1.97, "part": "piédroits"},
            ("piédroits", "M"): {"as_cm2_m": 1.97, "part": "piédroits"},
        }

    def test_section_I_matches(self, oh11_envelope, oh11_historical):
        chain = design_section_chain(
            "I", "traverse", "inférieure", oh11_envelope,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=oh11_historical[("traverse", "I")]["as_cm2_m"],
        )
        assert chain.within_tolerance
        assert abs(chain.as_required_calculated_cm2_m - 6.75) < 0.15

    def test_section_A_matches(self, oh11_envelope, oh11_historical):
        chain = design_section_chain(
            "A", "traverse", "supérieure", oh11_envelope,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=oh11_historical[("traverse", "A")]["as_cm2_m"],
        )
        assert chain.within_tolerance
        assert abs(chain.as_required_calculated_cm2_m - 4.45) < 0.15

    def test_section_B1_matches(self, oh11_envelope, oh11_historical):
        chain = design_section_chain(
            "B1", "traverse", "supérieure", oh11_envelope,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=oh11_historical[("traverse", "B")]["as_cm2_m"],
        )
        assert chain.within_tolerance

    def test_section_K_matches(self, oh11_envelope, oh11_historical):
        chain = design_section_chain(
            "K", "traverse", "supérieure", oh11_envelope,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=oh11_historical[("traverse", "K")]["as_cm2_m"],
        )
        assert chain.within_tolerance

    def test_section_C_matches(self, oh11_envelope, oh11_historical):
        chain = design_section_chain(
            "C", "radier", "inférieure", oh11_envelope,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=oh11_historical[("radier", "C")]["as_cm2_m"],
        )
        assert chain.within_tolerance

    def test_section_D6_matches(self, oh11_envelope, oh11_historical):
        chain = design_section_chain(
            "D6", "radier", "inférieure", oh11_envelope,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=oh11_historical[("radier", "D")]["as_cm2_m"],
        )
        assert chain.within_tolerance

    def test_section_B4_matches(self, oh11_envelope, oh11_historical):
        chain = design_section_chain(
            "B4", "piédroits", None, oh11_envelope,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=oh11_historical[("piédroits", "B")]["as_cm2_m"],
        )
        assert chain.within_tolerance

    def test_section_D4_matches(self, oh11_envelope, oh11_historical):
        chain = design_section_chain(
            "D4", "piédroits", None, oh11_envelope,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=oh11_historical[("piédroits", "D")]["as_cm2_m"],
        )
        assert chain.within_tolerance

    def test_section_M_nc_applied_as_min(self, oh11_envelope, oh11_historical):
        chain = design_section_chain(
            "M", "piédroits", "intérieure", oh11_envelope,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0,
            as_min_cm2_m=1.97,
            historical_as=oh11_historical[("piédroits", "M")]["as_cm2_m"],
        )
        assert chain.discrepancy_classification == "NC_APPLIED_AS_MIN"

    def test_all_design_chains(self, oh11_envelope, oh11_historical):
        chains = build_all_section_chains(
            oh11_envelope, oh11_historical,
            e_m=0.25, cover_m=0.04, fc28_mpa=25.0, as_min_cm2_m=1.97,
        )
        assert len(chains) == 9  # 9 rows in §II.6

        match_count = sum(1 for c in chains if c.within_tolerance)
        # At least 8 of 9 should match (M may differ due to As_min judgment)
        assert match_count >= 8

    def test_sigma_s_is_250(self):
        assert SIGMA_S_ADM_ELS == 250.0
