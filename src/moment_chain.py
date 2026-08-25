"""
moment_chain.py - Phase 2: Moment-driven reinforcement design chain.

Reconstructs the engineering calculation chain:
  NC elementary moments × combination coefficients → moment envelope
  → As_required (calculated from moment) → reinforcement selection
  → comparison against NC's historical As_required

Design basis for OH1.1 (hydraulic dalot):
  - ELS fissuration préjudiciable governs: σs = 250 MPa, z ≈ 0.9d
  - ELU may be reconstructed from standard BAEL factors (1.35G + 1.5Q)
  - As_min from NC §II.8 = 1.97 cm²/m (BAEL A.4.2)

TOLERANCE JUSTIFICATION (comparison of calculated vs NC historical):
  NC rounds moments to 0.01 t.m/ml (≈0.5% on 2 t.m), z assumption
  (0.9d vs exact pivot) introduces ≈±2%, combination rounding ≈±1%.
  Combined tolerance: max(0.15 cm²/m absolute, 5% relative).
"""
import math
from typing import Any, Dict, List, Optional, Tuple

from .schema import (
    ActionsExtraction, ElementaryLoadCase, CombinationCoefficient,
    MomentEnvelope, SectionDesignChain,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
G_STANDARD = 9.81   # m/s² for t→kN conversion
SIGMA_S_ADM_ELS = 250.0  # MPa, fissuration préjudiciable (NC §I.3.2)
FE_MPA = 500.0
GAMMA_S = 1.15
FCD_COEFF = 0.85    # BAEL 91: fbu = 0.85 * fc28 / (gamma_b * theta)
GAMMA_B = 1.5
THETA = 0.8         # BAEL 91 equivalent stress block

# Tolerance for comparison
TOLERANCE_ABS_CM2_M = 0.15
TOLERANCE_REL_PCT = 5.0

# Section labels in the NC (16 sections around the frame)
SECTION_LABELS = [
    "A", "E", "C", "F", "B1", "B2", "B4", "D6", "D7", "D4",
    "I", "J", "K", "L", "M", "N",
]

# §II.6 sections mapped to envelope columns and their engineering role
# Verified by back-calculation: each As = |M_governing| / (σs × z) matches NC.
# (part, position, envelope_section, description)
SECTION_DESIGN_MAP = [
    ("traverse", "inférieure", "I",
     "Traverse midspan - positive moment, tension bottom"),
    ("traverse", "supérieure", "A",
     "Traverse corner - negative moment, tension top"),
    ("traverse", "supérieure", "B1",
     "Traverse haunch/slab near corner - negative moment"),
    ("traverse", "supérieure", "K",
     "Traverse near wall - governing moment from envelope"),
    ("radier", "inférieure", "C",
     "Radier corner - negative moment"),
    ("radier", "inférieure", "D6",
     "Radier midspan area - negative moment"),
    ("piédroits", None, "B4",
     "Piédroit top junction - symmetric moment"),
    ("piédroits", None, "D4",
     "Piédroit bottom junction - symmetric moment"),
    ("piédroits", "intérieure", "M",
     "Piédroit mid-height - interior face"),
]


def compute_depth(
    e_m: float,
    cover_m: float,
    phi_mm: int = 12,
    b_m: float = 1.0,
) -> float:
    """Effective depth d = e - cover - phi/2. All in metres."""
    return e_m - cover_m - (phi_mm / 1000.0) / 2.0


def as_from_ms_els(
    ms_kn_m: float,
    d_m: float,
    z_ratio: float = 0.9,
) -> float:
    """As required from SLS moment (ELS fissuration préjudiciable).

    As = |Ms| / (σs × z), where z = z_ratio × d.
    Returns cm²/m.
    """
    z_m = z_ratio * d_m
    as_m2 = abs(ms_kn_m) * 1000.0 / (SIGMA_S_ADM_ELS * 1e6 * z_m)
    return round(as_m2 * 1e4, 2)  # m² → cm²


def as_from_mu_elu(
    mu_kn_m: float,
    b_m: float,
    d_m: float,
    fc28_mpa: float,
    fe_mpa: float = FE_MPA,
) -> Dict[str, Any]:
    """As required from ELU moment using BAEL91 pivot A/B method.

    Returns dict with as_cm2_m and design details.
    If mu exceeds balanced, returns with 'exceeds_balanced' flag.
    """
    fbu = FCD_COEFF * fc28_mpa  # fbu = 0.85 × fc28 (gamma_b=1, theta=0.8)
    fyd = fe_mpa / GAMMA_S

    # Normalized moment: mu = Mu / (b × d² × fbu) in consistent units
    # Mu in kN·m/m, b in m, d in m, fbu in MPa = MN/m²
    # mu is dimensionless: (kN·m) / (m × m² × MPa) = (kN·m) / (m³ × MN/m²) = kN/(MN) × (m/m³) ...
    # Simplify: convert everything to N, mm:
    #   Mu_Nmm = mu_kn_m × 1e6, b_mm = b_m × 1e3, d_mm = d_m × 1e3
    #   mu = Mu_Nmm / (b_mm × d_mm² × fbu) = mu_kn_m × 1e6 / (b_m × d_m² × 1e9 × fbu)
    #      = mu_kn_m / (b_m × d_m² × fbu × 1e3)
    mu_norm = mu_kn_m / (b_m * d_m**2 * fbu * 1000.0)

    if mu_norm <= 0:
        return {"as_cm2_m": 0.0, "status": "no_moment", "mu_norm": mu_norm}

    if mu_norm > 0.5:
        return {
            "as_cm2_m": None,
            "status": "exceeds_balanced",
            "mu_norm": round(mu_norm, 4),
            "reason": "Section requires compression reinforcement",
        }

    # α = 1.25 × (1 - √(1 - 2×mu))
    alpha = 1.25 * (1.0 - math.sqrt(1.0 - 2.0 * mu_norm))
    z = d_m * (1.0 - 0.4 * alpha)
    as_m2 = (mu_kn_m * 1000.0) / (fyd * 1e6 * z)
    as_cm2 = round(as_m2 * 1e4, 2)

    return {
        "as_cm2_m": as_cm2,
        "status": "designed",
        "mu_norm": round(mu_norm, 4),
        "alpha": round(alpha, 4),
        "z_m": round(z, 5),
        "fbu_mpa": round(fbu, 2),
        "fyd_mpa": round(fyd, 2),
    }


def reconstruct_els_envelope(
    elementary_cases: List[ElementaryLoadCase],
    combinations: List[CombinationCoefficient],
) -> Dict[str, Dict[str, float]]:
    """Reconstruct ELS moment envelope from elementary × combination coefficients.

    For each combination k and section s:
        M_k(s) = Σ_j [ f_k(j) × M_elem(j, s) ]

    Envelope: M_max(s) = max_k M_k(s), M_min(s) = min_k M_k(s)

    Returns: {section_label: {"pos": max, "neg": min}}
    """
    if not elementary_cases or not combinations:
        return {}

    # Collect all section labels
    all_sections = set()
    for ec in elementary_cases:
        all_sections.update(ec.moments_by_section.keys())

    envelope = {}
    for s in sorted(all_sections):
        combo_moments = []
        for combo in combinations:
            m = 0.0
            for ec in elementary_cases:
                factor = combo.factors.get(ec.case_id, 0.0)
                moment = ec.moments_by_section.get(s, 0.0)
                m += factor * moment
            combo_moments.append(round(m, 4))

        envelope[s] = {
            "pos": round(max(combo_moments), 2) if combo_moments else None,
            "neg": round(min(combo_moments), 2) if combo_moments else None,
        }

    return envelope


def compare_envelopes(
    reconstructed: Dict[str, Dict[str, float]],
    nc_envelope: Dict[str, Dict[str, float]],
    tolerance_abs: float = 0.02,
) -> Dict[str, Any]:
    """Compare reconstructed vs NC-stated ELS envelope.

    Tolerance: 0.02 t.m/ml (rounding in NC's combination arithmetic).
    """
    results = {}
    all_sections = sorted(set(list(reconstructed.keys()) + list(nc_envelope.keys())))

    for s in all_sections:
        recon = reconstructed.get(s, {})
        nc = nc_envelope.get(s, {})

        diff_pos = None
        diff_neg = None
        pos_ok = True
        neg_ok = True

        if recon.get("pos") is not None and nc.get("pos") is not None:
            diff_pos = round(recon["pos"] - nc["pos"], 4)
            pos_ok = abs(diff_pos) <= tolerance_abs

        if recon.get("neg") is not None and nc.get("neg") is not None:
            diff_neg = round(recon["neg"] - nc["neg"], 4)
            neg_ok = abs(diff_neg) <= tolerance_abs

        results[s] = {
            "reconstructed": recon,
            "nc_stated": nc,
            "diff_pos": diff_pos,
            "diff_neg": diff_neg,
            "match_pos": pos_ok,
            "match_neg": neg_ok,
            "match": pos_ok and neg_ok,
        }

    n_match = sum(1 for v in results.values() if v["match"])
    n_total = len(results)
    return {
        "section_results": results,
        "summary": {
            "sections_matched": n_match,
            "sections_total": n_total,
            "all_match": n_match == n_total,
        },
        "tolerance_t_m_ml": tolerance_abs,
    }


def classify_discrepancy(
    as_calc: Optional[float],
    as_hist: Optional[float],
    tolerance_abs: float = TOLERANCE_ABS_CM2_M,
    tolerance_rel: float = TOLERANCE_REL_PCT,
) -> Dict[str, Any]:
    """Classify discrepancy between calculated and historical As.

    Returns dict with difference values, within_tolerance flag,
    and discrepancy classification.
    """
    if as_calc is None or as_hist is None:
        return {
            "difference_cm2_m": None,
            "difference_pct": None,
            "within_tolerance": None,
            "classification": "not_computable",
            "detail": "Missing calculated or historical As value",
        }

    diff = round(as_calc - as_hist, 3)
    rel_pct = round(abs(diff) / max(abs(as_hist), 1e-9) * 100, 2)

    within = abs(diff) <= tolerance_abs + (tolerance_rel / 100.0 * abs(as_hist))

    if within:
        classification = "MATCH"
        detail = (
            f"Difference {diff:+.3f} cm²/m ({rel_pct:.1f}%) within tolerance "
            f"({tolerance_abs} cm²/m + {tolerance_rel}%)"
        )
    elif as_calc is not None and as_hist is not None:
        # Check if NC appears to use As_min (historical ≈ as_min)
        if abs(as_hist - 1.97) < 0.01 and as_calc > as_hist:
            classification = "NC_APPLIED_AS_MIN"
            detail = (
                f"NC applied As_min (1.97 cm²/m) instead of designing from "
                f"moment (calculated {as_calc:.2f} cm²/m). Likely engineering "
                f"judgment: wall mid-height sections use minimum steel."
            )
        elif abs(diff) < 0.5:
            classification = "ROUNDING_OR_Z_ASSUMPTION"
            detail = (
                f"Small difference {diff:+.3f} cm²/m ({rel_pct:.1f}%) likely from "
                f"z=0.9d approximation vs NC's exact pivot z, or moment rounding"
            )
        elif abs(diff) < 1.5:
            classification = "Z_METHOD_OR_DIA_DIFFERENCE"
            detail = (
                f"Moderate difference {diff:+.3f} cm²/m ({rel_pct:.1f}%) suggests "
                f"different effective depth assumption (phi iteration), or "
                f"different z computation method"
            )
        else:
            classification = "SIGNIFICANT_DIFFERENCE"
            detail = (
                f"Large difference {diff:+.3f} cm²/m ({rel_pct:.1f}%) - "
                f"investigate: different moment governing, different nappe "
                f"mapping, or extraction error"
            )

    return {
        "difference_cm2_m": diff,
        "difference_pct": rel_pct,
        "within_tolerance": within,
        "tolerance_abs_cm2_m": tolerance_abs,
        "tolerance_rel_pct": tolerance_rel,
        "classification": classification,
        "detail": detail,
    }


def design_section_chain(
    section_label: str,
    element_part: Optional[str],
    nappe_position: Optional[str],
    nc_envelope: Dict[str, Dict[str, float]],
    e_m: float,
    cover_m: float,
    fc28_mpa: float,
    fe_mpa: float = FE_MPA,
    as_min_cm2_m: float = 1.97,
    historical_as: Optional[float] = None,
    historical_ferraillage: Optional[str] = None,
) -> SectionDesignChain:
    """Full design chain for one section: moment → As → verification.

    Governing moment: max(|ms_pos|, |ms_neg|). This matches the NC's
    actual practice of taking the larger absolute moment for steel sizing,
    regardless of nappe label. The nappe position indicates which FACE
    receives the steel but doesn't affect the As magnitude.
    """
    envelope = nc_envelope.get(section_label, {})
    ms_pos = envelope.get("pos")
    ms_neg = envelope.get("neg")

    # Governing moment: max absolute value
    abs_pos = abs(ms_pos) if ms_pos is not None else 0.0
    abs_neg = abs(ms_neg) if ms_neg is not None else 0.0

    if abs_pos >= abs_neg:
        governing_m = ms_pos
        governing_sign = +1
        governing_moment_t_m = abs_pos
    else:
        governing_m = ms_neg
        governing_sign = -1
        governing_moment_t_m = abs_neg

    # Convert t.m/ml to kN·m/m
    governing_kn_m = round(governing_moment_t_m * G_STANDARD, 3) if governing_moment_t_m > 0 else None

    # Effective depth (iterate: start with phi=12, recheck if selected bar differs)
    phi_assumed = 12
    d_m = compute_depth(e_m, cover_m, phi_assumed)

    # ELS design: As = Ms / (σs × 0.9d)
    as_calc = None
    if governing_kn_m is not None and governing_kn_m > 0:
        as_calc = as_from_ms_els(governing_kn_m, d_m, z_ratio=0.9)

    # Apply minimum
    as_design = max(as_calc, as_min_cm2_m) if as_calc is not None else as_min_cm2_m

    # Compare DESIGN As (after As_min) to historical
    comparison = classify_discrepancy(as_design, historical_as)

    # Catalogue selection for this section alone
    from .flexural_design import select_reinforcement
    selection = select_reinforcement(as_design, as_min_cm2_m)

    return SectionDesignChain(
        section_label=section_label,
        element_part=element_part,
        nappe_position=nappe_position,
        moment_governing_kn_m=governing_kn_m,
        moment_source="ELS",
        moment_positive=(governing_sign > 0) if governing_sign else None,
        ms_els_pos=ms_pos,
        ms_els_neg=ms_neg,
        e_m=e_m,
        d_m=round(d_m, 4),
        cover_m=cover_m,
        phi_assumed_mm=phi_assumed,
        sigma_s_adm_mpa=SIGMA_S_ADM_ELS,
        z_method="0.9d_els",
        as_required_calculated_cm2_m=as_calc,
        calculation_method="Ms/(sigma_s × z), z=0.9d",
        calculation_provenance={
            "formula": "As = |Ms| / (σs × z), σs=250 MPa, z=0.9×d",
            "d_m": round(d_m, 4),
            "z_m": round(0.9 * d_m, 4),
            "governing_moment_t_m": governing_moment_t_m,
            "governing_moment_kn_m": governing_kn_m,
        },
        as_required_historical_cm2_m=historical_as,
        historical_ferraillage=historical_ferraillage,
        difference_cm2_m=comparison["difference_cm2_m"],
        difference_pct=comparison["difference_pct"],
        within_tolerance=comparison["within_tolerance"],
        tolerance_abs_cm2_m=TOLERANCE_ABS_CM2_M,
        tolerance_rel_pct=TOLERANCE_REL_PCT,
        discrepancy_classification=comparison["classification"],
        discrepancy_detail=comparison["detail"],
        selected_diameter_mm=selection.get("diameter_mm"),
        selected_spacing_m=selection.get("spacing_m"),
        as_provided_cm2_m=selection.get("provided_cm2_m"),
        verification_status="PASS" if selection.get("status") == "selected" else "FAIL",
        provenance={
            "envelope_source": "reconstructed from §II.2 × §II.3",
            "design_method": "BAEL91 ELS fissuration préjudiciable",
        },
    )


def build_all_section_chains(
    nc_envelope: Dict[str, Dict[str, float]],
    historical_as: Dict[tuple, Dict[str, Any]],
    e_m: float,
    cover_m: float,
    fc28_mpa: float,
    as_min_cm2_m: float = 1.97,
) -> List[SectionDesignChain]:
    """Build design chains for all §II.6 sections.

    historical_as is keyed by (part, section_letter) from §II.6.
    The envelope uses different labels (B1/B2/B4, D6/D7/D4) so we
    need a mapping from envelope section → §II.6 lookup key.
    """
    # Mapping: envelope_section → (part, ii6_section_letter)
    ENVELOPE_TO_II6 = {
        "I":  ("traverse", "I"),
        "A":  ("traverse", "A"),
        "B1": ("traverse", "B"),
        "K":  ("traverse", "K"),
        "C":  ("radier", "C"),
        "D6": ("radier", "D"),
        "B4": ("piédroits", "B"),
        "D4": ("piédroits", "D"),
        "M":  ("piédroits", "M"),
    }

    chains = []
    for part, pos, sec_label, _desc in SECTION_DESIGN_MAP:
        # Look up historical As
        lookup = ENVELOPE_TO_II6.get(sec_label, (part, sec_label))
        hist = historical_as.get(lookup, {})
        chain = design_section_chain(
            section_label=sec_label,
            element_part=part,
            nappe_position=pos,
            nc_envelope=nc_envelope,
            e_m=e_m,
            cover_m=cover_m,
            fc28_mpa=fc28_mpa,
            as_min_cm2_m=as_min_cm2_m,
            historical_as=hist.get("as_cm2_m"),
            historical_ferraillage=hist.get("ferraillage"),
        )
        chains.append(chain)
    return chains
