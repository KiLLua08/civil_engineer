"""
flexural_design.py - BAEL91-consistent flexural reinforcement selection.

PHASE 1 SCOPE
-------------
The Note de Calcul provides, per section, the required steel section
As (cm2/m) obtained from the moment envelope. This module selects a standard
bar/spacing combination such that:

    As_provided >= As_required   (cm2/m vs cm2/m)
    As_provided >= As_min        (cm2/m vs cm2/m)

Both verifications use the SAME unit basis (per metre width). There is no
comparison of total steel area against a per-metre minimum anywhere here.

The bar catalogue is an INDUSTRY-STANDARD ASSUMPTION (HA diameters and
common detailing spacings used across the project corpus). It is NOT taken
from any historical document, and never from the NC adopted solution. The
assumption is disclosed in every result via CATALOG_PROVENANCE.

SELECTION RULE (deterministic, documented):
  among all (diameter, spacing) combinations of the catalogue satisfying
  As_provided >= requirement, pick the combination with the SMALLEST
  As_provided (minimal over-provision); ties broken by LARGER spacing first,
  then SMALLER diameter.

Not yet implemented (flagged, not claimed): moment-driven sizing from
Mu/Ms. When the moment envelope extraction lands (Phase 2), the governing
action will compute As_required internally; today As_required comes from
the NC's own calculation, which IS the moment-envelope outcome.
"""
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Catalogue assumptions (industry standard - NOT extracted, NOT historical)
# ---------------------------------------------------------------------------
BAR_DIAMETERS_MM = [6, 8, 10, 12, 14, 16, 20]
SPACINGS_M = [0.07, 0.08, 0.09, 0.10, 0.12, 0.15, 0.18, 0.20, 0.25, 0.30]

CATALOG_PROVENANCE = {
    "kind": "assumption",
    "description": (
        "Standard HA product diameters and common detailing spacings. "
        "Industry-standard catalogue, independent of any historical "
        "document or NC adopted solution."
    ),
    "bar_diameters_mm": BAR_DIAMETERS_MM,
    "spacings_m": SPACINGS_M,
}


def area_cm2_per_m(diameter_mm: int, spacing_m: float) -> float:
    """Steel area of one bar layer, expressed per metre width [cm2/m].

    As = (pi * phi^2 / 4) * (1 / s), with lengths consistent:
    bar area in cm2 multiplied by number of bars per metre.
    """
    a_bar_cm2 = math.pi * (diameter_mm / 10.0) ** 2 / 4.0
    bars_per_m = 1.0 / spacing_m
    return round(a_bar_cm2 * bars_per_m, 3)


def verify_steel_area(
    as_provided_cm2_m: float,
    as_required_cm2_m: Optional[float],
    as_min_cm2_m: Optional[float],
) -> Dict[str, Any]:
    """
    Same-basis verification: everything in cm2 per metre width.

    Returns two INDEPENDENT checks:
      vs_required : As_provided >= As_required   (strength requirement)
      vs_min      : As_provided >= As_min        (minimum steel, BAEL A.4.2)
    A missing requirement yields status 'not_evaluated' - never a silent pass.
    """
    checks = {}
    for name, req in (("vs_required", as_required_cm2_m),
                      ("vs_min", as_min_cm2_m)):
        if req is None:
            checks[name] = {
                "status": "not_evaluated",
                "reason": "requirement value unavailable",
                "as_reference_cm2_m": None,
                "margin_cm2_m": None,
            }
        else:
            margin = round(as_provided_cm2_m - req, 3)
            checks[name] = {
                "status": "PASS" if margin >= -1e-9 else "FAIL",
                "as_reference_cm2_m": req,
                "margin_cm2_m": margin,
            }
    return {
        "unit_basis": "cm2_per_metre_width",
        "as_provided_cm2_m": as_provided_cm2_m,
        "checks": checks,
        "satisfied": all(
            c["status"] == "PASS" for c in checks.values()
        ),
    }


def select_reinforcement(
    as_required_cm2_m: Optional[float],
    as_min_cm2_m: Optional[float],
) -> Dict[str, Any]:
    """
    Choose (diameter, spacing) from the standard catalogue.

    Requirement = max(As_required, As_min) when both known; falls back to
    whichever is available. Returns None fields + 'no_feasible_combination'
    if the catalogue cannot satisfy the demand.
    """
    demands = [d for d in (as_required_cm2_m, as_min_cm2_m) if d is not None]
    if not demands:
        return {
            "status": "not_evaluated",
            "reason": "no requirement available",
            "diameter_mm": None,
            "spacing_m": None,
            "provided_cm2_m": None,
        }

    requirement = max(demands)

    feasible = []
    total = 0
    for dia in BAR_DIAMETERS_MM:
        for spc in SPACINGS_M:
            total += 1
            prov = area_cm2_per_m(dia, spc)
            if prov >= requirement - 1e-9:
                feasible.append((prov, spc, dia))

    if not feasible:
        return {
            "status": "no_feasible_combination",
            "requirement_cm2_m": requirement,
            "catalogue_max_cm2_m": area_cm2_per_m(
                max(BAR_DIAMETERS_MM), min(SPACINGS_M)
            ),
            "diameter_mm": None,
            "spacing_m": None,
            "provided_cm2_m": None,
        }

    # smallest provided As; tie -> larger spacing; tie -> smaller diameter
    prov, spc, dia = min(feasible, key=lambda t: (t[0], -t[1], t[2]))
    return {
        "status": "selected",
        "requirement_cm2_m": requirement,
        "diameter_mm": dia,
        "spacing_m": spc,
        "provided_cm2_m": prov,
        "bars_per_ml": round(1.0 / spc, 2),
        "combinations_evaluated": total,
        "feasible_combinations": len(feasible),
        "selection_rule": (
            "minimal provided As >= requirement; tie-break: larger spacing, "
            "then smaller diameter"
        ),
        "catalogue_provenance": CATALOG_PROVENANCE,
    }


@dataclass
class FlexuralDesignResult:
    """Full provenance chain for one designed section.

    SOURCE NC -> EXTRACTED INPUT -> FORMULA -> CALCULATED VALUE ->
    DESIGN DECISION -> PROVIDED REINFORCEMENT -> VERIFICATION
    """

    section_id: str
    part: Optional[str] = None
    position: Optional[str] = None

    # EXTRACTED INPUT
    as_required_cm2_m: Optional[float] = None
    as_min_cm2_m: Optional[float] = None
    source_page: Optional[int] = None
    source_text: Optional[str] = None

    # HISTORICAL REFERENCE ONLY (NC adopted solution) - never a design input
    historical_adopted_ferraillage: Optional[str] = None

    # recorded context (not consumed by Phase 1 sizing)
    b_m: float = 1.0
    h_m: Optional[float] = None
    cover_m: Optional[float] = None
    fc28_mpa: Optional[float] = None
    fe_mpa: Optional[float] = None

    # DESIGN DECISION
    diameter_mm: Optional[int] = None
    spacing_m: Optional[float] = None

    # PROVIDED REINFORCEMENT (calculated)
    provided_cm2_m: Optional[float] = None
    bars_per_ml: Optional[float] = None

    # VERIFICATION
    verification: Dict[str, Any] = field(default_factory=dict)

    # PROVENANCE CHAIN (explicit, serializable)
    provenance: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "section_id": self.section_id,
            "part": self.part,
            "position": self.position,
            "extracted_input": {
                "as_required_cm2_m": self.as_required_cm2_m,
                "as_min_cm2_m": self.as_min_cm2_m,
                "source_page": self.source_page,
                "source_text": self.source_text,
                "historical_adopted_ferraillage": (
                    self.historical_adopted_ferraillage
                ),
            },
            "context_recorded_not_consumed_phase1": {
                "b_m": self.b_m,
                "h_m": self.h_m,
                "cover_m": self.cover_m,
                "fc28_mpa": self.fc28_mpa,
                "fe_mpa": self.fe_mpa,
                "note": (
                    "h/cover/fc28/Fe recorded for traceability; Phase 1 "
                    "sizing consumes only As requirements. Moment-driven "
                    "sizing (Mu/Ms) arrives with envelope extraction."
                ),
            },
            "design_decision": {
                "diameter_mm": self.diameter_mm,
                "spacing_m": self.spacing_m,
                "rule": (self.provenance.get("design") or {}).get(
                    "selection_rule"
                ),
                "catalogue": (self.provenance.get("design") or {}).get(
                    "catalogue_provenance", {}
                ).get("description"),
            },
            "provided_reinforcement": {
                "as_provided_cm2_m": self.provided_cm2_m,
                "bars_per_ml": self.bars_per_ml,
                "formula": "As = (pi*phi^2/4) * (1/s)",
            },
            "verification": self.verification,
            "provenance_chain": [
                "SOURCE NC (Ferraillage principal table)",
                f"EXTRACTED INPUT As_required={self.as_required_cm2_m} cm2/m "
                f"(page {self.source_page})",
                "DESIGN DECISION catalogue selection "
                f"(HA{self.diameter_mm} @ {self.spacing_m} m)",
                f"PROVIDED As={self.provided_cm2_m} cm2/m",
                f"VERIFICATION {self.verification.get('checks', {}).get('vs_required', {}).get('status')} "
                f"(required) / "
                f"{self.verification.get('checks', {}).get('vs_min', {}).get('status')} (min)",
            ],
            "provenance_detail": self.provenance,
        }


def size_flexural_reinforcement(
    section_identifier: str,
    governing_action: Optional[Dict[str, Any]] = None,
    b_m: float = 1.0,
    h_m: Optional[float] = None,
    cover_m: Optional[float] = None,
    fc28_mpa: Optional[float] = None,
    fe_mpa: Optional[float] = None,
    required_as_cm2_m: Optional[float] = None,
    as_min_cm2_m: Optional[float] = None,
    source_page: Optional[int] = None,
    source_text: Optional[str] = None,
    part: Optional[str] = None,
    position: Optional[str] = None,
    historical_adopted_ferraillage: Optional[str] = None,
) -> FlexuralDesignResult:
    """
    Size one flexural layer for one section strip (default b = 1 m).

    Parameters mirror the audit contract:
      section_identifier : NC section label / zone id
      governing_action   : {'mu_kn_m': ...} when available. In Phase 1 the
                           NC's As_required already embodies the governing
                           action; passing mu is optional metadata.
      required_as_cm2_m  : engineering requirement (NC-computed)
      as_min_cm2_m       : minimum steel requirement (NC-stated)

    Returns a FlexuralDesignResult carrying the complete provenance chain.
    """
    selection = select_reinforcement(required_as_cm2_m, as_min_cm2_m)

    provided = selection.get("provided_cm2_m")
    verification = (
        verify_steel_area(provided, required_as_cm2_m, as_min_cm2_m)
        if provided is not None
        else {"status": selection["status"], "unit_basis": "cm2_per_metre_width"}
    )

    result = FlexuralDesignResult(
        section_id=section_identifier,
        part=part,
        position=position,
        as_required_cm2_m=required_as_cm2_m,
        as_min_cm2_m=as_min_cm2_m,
        source_page=source_page,
        source_text=source_text,
        historical_adopted_ferraillage=historical_adopted_ferraillage,
        b_m=b_m,
        h_m=h_m,
        cover_m=cover_m,
        fc28_mpa=fc28_mpa,
        fe_mpa=fe_mpa,
        diameter_mm=selection.get("diameter_mm"),
        spacing_m=selection.get("spacing_m"),
        provided_cm2_m=provided,
        bars_per_ml=selection.get("bars_per_ml"),
        verification=verification,
    )
    result.provenance = {
        "source": {
            "document": "NC",
            "table": "II.6 Ferraillage principal (demand columns only)",
            "page": source_page,
            "source_text": source_text,
        },
        "extracted_input": {
            "as_required_cm2_m": required_as_cm2_m,
            "as_min_cm2_m": as_min_cm2_m,
        },
        "governing_action": governing_action or {
            "note": (
                "Phase 1: As_required from NC embodies the moment envelope "
                "outcome; explicit Mu extraction pending."
            ),
        },
        "design": selection,
    }
    return result


def size_sections(
    sections: List[Any],
    as_min_cm2_m: Optional[float],
    h_m: Optional[float] = None,
    cover_m: Optional[float] = None,
    fc28_mpa: Optional[float] = None,
    fe_mpa: Optional[float] = None,
) -> List[FlexuralDesignResult]:
    """Size every SectionRequirement coming from the extractor."""
    results = []
    for sec in sections:
        results.append(size_flexural_reinforcement(
            section_identifier=(
                f"{(sec.part or '').upper()}-{sec.section}-{sec.position or ''}"
            ),
            b_m=1.0,
            h_m=h_m,
            cover_m=cover_m,
            fc28_mpa=fc28_mpa,
            fe_mpa=fe_mpa,
            required_as_cm2_m=sec.as_required_cm2_m,
            as_min_cm2_m=as_min_cm2_m,
            source_page=sec.source_page,
            source_text=sec.source_text,
            part=sec.part,
            position=sec.position,
            historical_adopted_ferraillage=sec.historical_adopted_ferraillage,
        ))
    return results
