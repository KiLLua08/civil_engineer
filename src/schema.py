"""
schema.py - Structured internal schema for civil engineering projects.

Defines the canonical data model for extracted engineering information.
No invented fields - only what the source documents can provide.
"""
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any


@dataclass
class BarDimension:
    length: Optional[float] = None
    width: Optional[float] = None
    height: Optional[float] = None
    bending_radius: Optional[float] = None


@dataclass
class ReinforcementBar:
    mark: Optional[str] = None
    diameter: Optional[int] = None
    spacing: Optional[float] = None
    quantity: Optional[int] = None
    location: Optional[str] = None
    shape: Optional[str] = None
    dimensions: Optional[BarDimension] = None
    source_page: Optional[int] = None
    source_text: Optional[str] = None


@dataclass
class ReinforcementZone:
    zone_id: Optional[str] = None
    description: Optional[str] = None
    bars: List[ReinforcementBar] = field(default_factory=list)
    source_page: Optional[int] = None


@dataclass
class Reinforcement:
    bars: List[ReinforcementBar] = field(default_factory=list)
    zones: List[ReinforcementZone] = field(default_factory=list)
    raw_text: Optional[str] = None
    source_pages: List[int] = field(default_factory=list)


@dataclass
class Materials:
    concrete_class: Optional[str] = None
    fc28: Optional[float] = None
    steel_grade: Optional[str] = None
    fe: Optional[float] = None
    enrobage: Optional[float] = None
    source_page: Optional[int] = None
    source_text: Optional[str] = None


@dataclass
class Geometry:
    largeur: Optional[float] = None
    hauteur: Optional[float] = None
    epaisseur: Optional[float] = None
    longueur: Optional[float] = None
    description: Optional[str] = None
    source_page: Optional[int] = None
    source_text: Optional[str] = None


@dataclass
class SectionRequirement:
    """One row of the NC 'Ferraillage principal' table (section demand).

    as_required_cm2_m is the ENGINEERING REQUIREMENT computed by the NC from
    the moment envelope - used as design input. The adopted bar solution in
    the same row (ferraillage text) is HISTORICAL REFERENCE ONLY and must
    never feed the sizing algorithm.
    """
    part: Optional[str] = None            # traverse / radier / piédroits
    section: Optional[str] = None         # NC section label (A, B, C, ...)
    position: Optional[str] = None        # supérieure / inférieure / intérieure
    as_required_cm2_m: Optional[float] = None
    source_page: Optional[int] = None
    source_text: Optional[str] = None

    # --- historical reference only (NOT design input) ---
    historical_adopted_ferraillage: Optional[str] = None
    historical_adopted_diameters_mm: Optional[List[int]] = None


@dataclass
class Calculations:
    tau_max: Optional[float] = None
    tau_lim: Optional[float] = None
    qmax: Optional[float] = None
    as_min: Optional[float] = None
    as_max: Optional[float] = None
    mu: Optional[float] = None

    # --- Phase 1 engineering fields (extracted from NC) ---
    qmax_t_ml: Optional[float] = None            # raw, tonne-force per metre
    qmax_kn_m: Optional[float] = None            # converted (g = 9.81 m/s2)
    tau_u_max_mpa: Optional[float] = None        # NC-stated max shear stress
    tau_lim_mpa: Optional[float] = None          # NC-stated shear limit
    as_min_nc_cm2_m: Optional[float] = None      # NC's own minimum steel
    as_required_by_section: List[SectionRequirement] = field(default_factory=list)

    description: Optional[str] = None
    source_page: Optional[int] = None
    source_text: Optional[str] = None
    provenance: Dict[str, Any] = field(default_factory=dict)
    """field name -> {page, source_text} for every extracted value."""


@dataclass
class ElementaryLoadCase:
    """One load case from §II.2: resolved moment per section (t.m/ml)."""
    case_id: Optional[str] = None          # Ptr, PR, Pmax, Bc1, ...
    category: Optional[str] = None         # permanent / variable / earth_pressure / construction
    moments_by_section: Dict[str, float] = field(default_factory=dict)
    # section_label -> moment value in t.m/ml (Kleinlogel result × intensity)
    provenance: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CombinationCoefficient:
    """One row of §II.3 (ELS or ELU): factor per load case."""
    combo_id: Optional[str] = None          # "ELS 1", "ELU 1", ...
    regime: Optional[str] = None            # "ELS" / "ELU"
    factors: Dict[str, float] = field(default_factory=dict)
    # load_case_id -> factor (e.g. {"Ptr": 1.0, "Pmax": 1.0, "Bc1": 1.2, ...})
    provenance: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MomentEnvelope:
    """Computed or extracted governing moment per section (t.m/ml)."""
    section_label: Optional[str] = None     # A, B1, I, K, ...
    ms_els_pos: Optional[float] = None     # max positive ELS moment
    ms_els_neg: Optional[float] = None     # min negative ELS moment
    mu_elu_pos: Optional[float] = None     # max positive ELU moment (if computed)
    mu_elu_neg: Optional[float] = None     # min negative ELU moment (if computed)
    governing_action: Optional[str] = None  # "ELS" / "ELU"
    governing_moment_kn_m: Optional[float] = None  # absolute governing
    governing_sign: Optional[int] = None    # +1 or -1
    provenance: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SectionDesignChain:
    """Full reconstruction chain for one section:
    moment → As_calculated → As_historical → comparison."""
    section_label: Optional[str] = None
    element_part: Optional[str] = None       # traverse / radier / piédroits
    nappe_position: Optional[str] = None     # supérieure / inférieure / intérieure

    # MOMENT
    moment_governing_kn_m: Optional[float] = None
    moment_source: Optional[str] = None      # "ELS" / "ELU"
    moment_positive: Optional[bool] = None
    ms_els_pos: Optional[float] = None
    ms_els_neg: Optional[float] = None
    mu_elu_pos: Optional[float] = None
    mu_elu_neg: Optional[float] = None

    # DESIGN PARAMETERS
    e_m: Optional[float] = None              # slab thickness
    d_m: Optional[float] = None              # effective depth
    cover_m: Optional[float] = None
    phi_assumed_mm: Optional[int] = None     # initial bar diameter for d calc
    sigma_s_adm_mpa: Optional[float] = None # 250 for ELS fissuration préjudiciable
    fyd_mpa: Optional[float] = None          # fe/1.15 for ELU
    z_method: Optional[str] = None           # "0.9d_els" / "pivot_a_b_elu"

    # CALCULATED As (from moment)
    as_required_calculated_cm2_m: Optional[float] = None
    calculation_method: Optional[str] = None  # "Ms/(sigma_s*z)" / "Mu/(fyd*z)"
    calculation_provenance: Dict[str, Any] = field(default_factory=dict)

    # HISTORICAL As (from NC §II.6, reference only)
    as_required_historical_cm2_m: Optional[float] = None
    historical_ferraillage: Optional[str] = None

    # COMPARISON
    difference_cm2_m: Optional[float] = None  # calculated - historical
    difference_pct: Optional[float] = None    # relative difference %
    within_tolerance: Optional[bool] = None
    tolerance_abs_cm2_m: Optional[float] = None
    tolerance_rel_pct: Optional[float] = None
    discrepancy_classification: Optional[str] = None
    discrepancy_detail: Optional[str] = None

    # REINFORCEMENT (catalogue selection from calculated As)
    selected_diameter_mm: Optional[int] = None
    selected_spacing_m: Optional[float] = None
    as_provided_cm2_m: Optional[float] = None
    verification_status: Optional[str] = None

    provenance: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ActionsExtraction:
    """Complete extraction of raw engineering actions from the NC."""
    # §II.1 raw load values
    load_values: Dict[str, Any] = field(default_factory=dict)
    # e.g. {"ptr_t_m2": 0.625, "pr_t_m2": 1.11, ...}

    # §II.2 elementary moments (post-Kleinlogel)
    elementary_cases: List[ElementaryLoadCase] = field(default_factory=list)

    # §II.3 combination coefficients
    combinations: List[CombinationCoefficient] = field(default_factory=list)

    # §II.4 NC's own ELS envelope (from table)
    nc_els_envelope: Dict[str, Dict[str, float]] = field(default_factory=dict)
    # section -> {"pos": float, "neg": float}

    # §II.6 historical As per section
    historical_as: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    # section -> {"as_cm2_m": float, "part": str, "position": str, "ferraillage": str}

    provenance: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractedDocument:
    filename: Optional[str] = None
    path: Optional[str] = None
    doc_type: Optional[str] = None
    pages_total: Optional[int] = None
    pages_with_text: Optional[int] = None
    is_scanned: Optional[bool] = None


@dataclass
class ProjectData:
    project_id: str
    family: Optional[str] = None
    status: Optional[str] = None
    co_file: Optional[str] = None
    nc_file: Optional[str] = None
    fr_file: Optional[str] = None
    geometry: Optional[Geometry] = None
    materials: Optional[Materials] = None
    calculations: Optional[Calculations] = None
    reinforcement: Optional[Reinforcement] = None
    co_extracted: Optional[ExtractedDocument] = None
    nc_extracted: Optional[ExtractedDocument] = None
    fr_extracted: Optional[ExtractedDocument] = None
    missing_fields: List[str] = field(default_factory=list)
    extraction_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to dict for JSON output."""
        from dataclasses import asdict

        def _clean(obj):
            if obj is None:
                return None
            if hasattr(obj, '__dataclass_fields__'):
                d = {}
                for k, v in asdict(obj).items():
                    if v is not None:
                        d[k] = v
                return d if d else None
            return obj

        result = {}
        for k, v in asdict(self).items():
            if v is not None and v != [] and v != "":
                if isinstance(v, list) and all(isinstance(i, dict) for i in v):
                    cleaned = [i for i in v if i]
                    if cleaned:
                        result[k] = cleaned
                elif isinstance(v, dict):
                    cleaned = {dk: dv for dk, dv in v.items() if dv is not None}
                    if cleaned:
                        result[k] = cleaned
                else:
                    result[k] = v
        return result
