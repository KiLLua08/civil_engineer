"""
agent.py - Civil Engineering Automation Pipeline

Single-project pipeline:
  CO + NC -> engineering model -> calculations -> reinforcement design
  -> generated FR -> DXF -> nomenclature -> validation

No fake engineering fallbacks. No sample documents.
If required data is missing, generation stops with a clear error.
"""
import json
from typing import Any, Dict, List, Optional, Tuple
from pathlib import Path
from datetime import datetime

from .dataset_index import build_dataset_index
from .extractor import ProjectExtractor, G_STANDARD
from .schema import ProjectData, ActionsExtraction
from .engineering_calc import BAEL91
from .flexural_design import size_sections, FlexuralDesignResult
from .moment_chain import (
    reconstruct_els_envelope, compare_envelopes, build_all_section_chains,
    SECTION_DESIGN_MAP,
)
from .ferraillage_generator import (
    DalotDXFGenerator, NomenclatureGenerator, DrawingConfig
)


class CivilAgent:
    """
    Engineering automation pipeline.

    Processes ONE project at a time:
      CO + NC -> normalized engineering model -> calculations
      -> reinforcement design -> DXF -> nomenclature -> validation
    """

    REQUIRED_FIELDS = [
        "geometry.largeur",
        "geometry.hauteur",
        "geometry.epaisseur",
        "materials.fc28",
        "materials.fe",
        "materials.enrobage",
        # Phase 1: the NC's own minimum-steel value is a design input.
        "calculations.as_min_nc_cm2_m",
    ]

    def __init__(self, data_dir: str = "./data", output_dir: str = "./output"):
        self.data_dir = data_dir
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.extractor = ProjectExtractor()

    def generate_ferraillage(self, project_id: str) -> Dict:
        """
        Run the full pipeline on one project.

        Returns dict with:
          - project_id
          - engineering_model (ProjectData)
          - calculation_report
          - reinforcement_schedule
          - dxf_path
          - nomenclature_path
          - validation_report
          - error (if insufficient data)
        """
        result = {
            "project_id": project_id,
            "engineering_model": None,
            "calculation_report": None,
            "reinforcement_schedule": None,
            "dxf_path": None,
            "nomenclature_path": None,
            "validation_report": None,
            "error": None,
        }

        records = build_dataset_index(self.data_dir)
        project_record = None
        for r in records:
            if r["project_id"] == project_id:
                project_record = r
                break

        if project_record is None:
            result["error"] = f"Project {project_id} not found in dataset"
            return result

        if project_record.get("status") != "complete":
            result["error"] = (
                f"Project {project_id} is not complete. "
                f"Status: {project_record.get('status')}. "
                f"Only complete projects can be processed."
            )
            return result

        print("[STEP 1] Loading and extracting engineering model...")
        project_data = self.extractor.extract_project(project_id, project_record)
        result["engineering_model"] = project_data

        missing = self._validate_required_fields(project_data)
        if missing:
            result["error"] = (
                f"Insufficient engineering data to generate reinforcement. "
                f"Missing fields: {', '.join(missing)}"
            )
            return result

        calcs = project_data.calculations
        if not calcs or not calcs.as_required_by_section:
            result["error"] = (
                "No per-section steel demands (As_required) extracted from "
                "the NC 'Ferraillage principal' table. Engineering-driven "
                "design cannot proceed without them."
            )
            return result

        artifact_dir = self.output_dir / "artifacts" / project_id.replace(".", "_")
        artifact_dir.mkdir(parents=True, exist_ok=True)

        print("[STEP 2] Performing engineering calculations...")
        calc_report = self._run_calculations(project_data)
        result["calculation_report"] = calc_report

        print("[STEP 3] Extracting actions & computing moment envelope...")
        actions_extraction, moment_chain_report = (
            self._extract_actions_and_compute_envelope(project_data)
        )
        result["actions_extraction"] = actions_extraction
        result["moment_chain_report"] = moment_chain_report

        print("[STEP 4] Designing reinforcement (moment-driven)...")
        schedule, eng_report = self._design_reinforcement(
            project_data, calc_report, moment_chain_report
        )
        result["reinforcement_schedule"] = schedule
        result["shear_verification"] = eng_report["shear_verification"]

        self._write_engineering_report(eng_report, artifact_dir)

        print("[STEP 5] Generating DXF drawing (layout unchanged - NOT yet "
              "engineering-valid)...")
        dxf_path = self._generate_dxf(project_data, schedule, artifact_dir)
        result["dxf_path"] = str(dxf_path)

        print("[STEP 6] Generating nomenclature...")
        nom_path = self._generate_nomenclature(project_data, schedule, artifact_dir)
        result["nomenclature_path"] = str(nom_path)

        print("[STEP 7] Validating against historical references...")
        validation = self._validate_against_historical(
            project_data, schedule, eng_report, project_record
        )
        result["validation_report"] = validation

        self._save_pipeline_output(result, artifact_dir)

        return result

    def _validate_required_fields(self, project_data: ProjectData) -> list:
        """Check all required fields are present. Returns list of missing."""
        missing = []
        for field_path in self.REQUIRED_FIELDS:
            parts = field_path.split(".")
            obj = project_data
            for part in parts:
                if obj is None:
                    break
                obj = getattr(obj, part, None)
            if obj is None:
                missing.append(field_path)
        return missing

    def _run_calculations(self, project_data: ProjectData) -> Dict:
        """
        Build the calculation input report.

        Phase 1 policy (audit requirement 8): only parameters actually
        consumed by the design are emitted. fcd/fyd/min-ratio placeholders
        were removed; when moment-driven sizing lands, the BAEL parameters
        it truly needs (e.g. fbu = 0.85*fc28/(theta*gamma_b)) will be
        introduced at that point.
        """
        geo = project_data.geometry
        mat = project_data.materials
        calcs = project_data.calculations

        report = {
            "input": {
                "largeur_m": geo.largeur,
                "hauteur_m": geo.hauteur,
                # longitudinal dimension: NOT extracted -> never invented.
                # All quantities are therefore expressed per metre run.
                "longueur_m": getattr(geo, "longueur", None),
                "epaisseur_m": geo.epaisseur,
                "fc28_mpa": mat.fc28,
                "fe_mpa": mat.fe,
                # SLS admissible steel stress (250 MPa in OH1.1) is NOT fe:
                # it is deliberately not part of the design inputs.
                "sls_steel_stress_note": (
                    "sigma_s_adm from NC is a serviceability stress limit, "
                    "not the steel grade; excluded from ULS design inputs."
                ),
                "enrobage_cm": mat.enrobage,
            },
            "extracted_demands": {
                "as_min_nc_cm2_m": calcs.as_min_nc_cm2_m,
                "as_required_by_section": [
                    {
                        "part": s.part,
                        "section": s.section,
                        "position": s.position,
                        "as_required_cm2_m": s.as_required_cm2_m,
                        "source_page": s.source_page,
                        "historical_adopted_ferraillage": (
                            s.historical_adopted_ferraillage
                        ),
                    }
                    for s in calcs.as_required_by_section
                ],
            },
            "shear_input": {
                "qmax_t_ml": calcs.qmax_t_ml,
                "qmax_kn_m": calcs.qmax_kn_m,
                "tau_u_max_mpa_extracted": calcs.tau_u_max_mpa,
                "tau_lim_mpa_extracted": calcs.tau_lim_mpa,
            },
            "design_parameters": {
                "concrete_class": BAEL91.concrete_class(mat.fc28),
                "steel_class": BAEL91.steel_class(mat.fe),
                "note": (
                    "Labels only. No unused BAEL parameters are calculated "
                    "in Phase 1."
                ),
            },
            "quantity_representation": {
                "basis": "per_metre_run",
                "reason": (
                    "geometry.longueur unavailable in source documents; "
                    "absolute bar counts and total structure weight are "
                    "not computed (audit requirement 6)."
                ),
            },
            "source": "NC-extracted demands + BAEL91-consistent selection",
        }
        return report

    def _extract_actions_and_compute_envelope(
        self, project_data: ProjectData
    ) -> Tuple[ActionsExtraction, Dict]:
        """
        Phase 2: Extract raw actions, reconstruct ELS envelope, compute
        moment-driven As per section, compare to NC's historical As.

        Returns (actions_extraction, moment_chain_report).
        """
        calcs = project_data.calculations
        geo = project_data.geometry
        mat = project_data.materials

        nc_doc = None
        # Re-load the NC document for action extraction
        records = build_dataset_index(self.data_dir)
        for r in records:
            if r["project_id"] == project_data.project_id:
                nc_doc = self.extractor._load_doc(r["nc_path"])
                break

        if nc_doc is None:
            return ActionsExtraction(), {
                "status": "nc_doc_load_failed",
                "error": "Could not reload NC document for action extraction",
            }

        # Extract raw actions
        actions = self.extractor.nc_extractor.extract_actions(nc_doc)

        # Reconstruct ELS envelope from elementary × combinations
        reconstructed = reconstruct_els_envelope(
            actions.elementary_cases, actions.combinations
        )

        # Compare reconstructed vs NC's own envelope
        envelope_comparison = compare_envelopes(
            reconstructed, actions.nc_els_envelope
        )

        # Build design chains for all §II.6 sections
        cover_m = mat.enrobage / 100.0 if mat.enrobage else 0.04
        design_chains = build_all_section_chains(
            nc_envelope=actions.nc_els_envelope,  # use NC's envelope as reference
            historical_as=actions.historical_as,
            e_m=geo.epaisseur,
            cover_m=cover_m,
            fc28_mpa=mat.fc28,
            as_min_cm2_m=calcs.as_min_nc_cm2_m or 1.97,
        )

        # Also build chains from OUR reconstructed envelope for comparison
        reconstructed_chains = build_all_section_chains(
            nc_envelope=reconstructed,
            historical_as=actions.historical_as,
            e_m=geo.epaisseur,
            cover_m=cover_m,
            fc28_mpa=mat.fc28,
            as_min_cm2_m=calcs.as_min_nc_cm2_m or 1.97,
        )

        # Summary
        n_match = sum(
            1 for c in design_chains if c.within_tolerance
        )
        n_total = len(design_chains)

        report = {
            "status": "phase2_moment_chain_complete",
            "actions_summary": {
                "n_elementary_cases": len(actions.elementary_cases),
                "n_els_combinations": len(actions.combinations),
                "n_envelope_sections": len(actions.nc_els_envelope),
                "n_historical_sections": len(actions.historical_as),
                "load_values": actions.load_values,
            },
            "envelope_comparison": envelope_comparison,
            "design_chains_nc_envelope": [c.__dict__ for c in design_chains],
            "design_chains_reconstructed": [c.__dict__ for c in reconstructed_chains],
            "comparison_summary": {
                "sections_within_tolerance": n_match,
                "sections_total": n_total,
                "all_match": n_match == n_total if n_total > 0 else False,
                "tolerance": {
                    "abs_cm2_m": 0.15,
                    "rel_pct": 5.0,
                },
            },
            "chain_discrepancy_classes": {
                c.section_label: c.discrepancy_classification
                for c in design_chains
            },
            "validity_claim": (
                "Moment-driven As calculation reconstructed from "
                "§II.2 elementary moments × §II.3 ELS combinations. "
                "As_calculated compared to NC §II.6 historical As. "
                "NOT yet claimed fully engineering-valid."
            ),
        }

        return actions, report

    # -- zone mapping -----------------------------------------------------

    ZONE_BY_POSITION = [
        ("sup", "SUP"),
        ("inf", "INF"),
        ("int", "LAT"),
        ("ext", "LAT"),
    ]

    @classmethod
    def _zone_for_position(
        cls, position: Optional[str], part: Optional[str] = None
    ) -> Optional[str]:
        if position:
            pos = position.lower()
            for token, zone in cls.ZONE_BY_POSITION:
                if token in pos:
                    return zone
        # Wall rows may omit the nappe keyword - map by element part.
        if part and "pi" in part.lower() and "droit" in part.lower():
            return "LAT"
        return None

    def _design_reinforcement(
        self, project_data: ProjectData, calc_report: Dict,
        moment_chain_report: Optional[Dict] = None,
    ) -> Tuple[Dict, Dict]:
        """
        Phase 2: Moment-driven reinforcement design.

        Authoritative path:
          NC elementary moments × ELS combinations → moment envelope
          → As_required_calculated (from Ms with σs=250, z=0.9d)
          → catalogue selection (standard products, NOT historical data)
          → same-basis verification (cm2/m vs cm2/m)
          → shear verification tau_u <= tau_lim
          → schedule zones (per-metre quantities)

        Phase 1 As_required from §II.6 is kept as HISTORICAL REFERENCE ONLY.

        Returns (schedule, engineering_report).
        """
        geo = project_data.geometry
        mat = project_data.materials
        calcs = project_data.calculations

        cover_m = mat.enrobage / 100.0 if mat.enrobage else None

        # Phase 2: use moment-driven As if available
        moment_chains = (
            moment_chain_report.get("design_chains_nc_envelope", [])
            if moment_chain_report else []
        )

        if moment_chains:
            # Build SectionRequirement list from moment chain results
            from .schema import SectionRequirement
            dynamic_requirements = []
            for chain in moment_chains:
                as_calc = chain.get("as_required_calculated_cm2_m")
                as_hist = chain.get("as_required_historical_cm2_m")
                as_min = calcs.as_min_nc_cm2_m or 1.97
                # Design input = calculated As (moment-driven)
                as_design = max(as_calc, as_min) if as_calc is not None else as_min
                dynamic_requirements.append(SectionRequirement(
                    part=chain.get("element_part"),
                    section=chain.get("section_label"),
                    position=chain.get("nappe_position"),
                    as_required_cm2_m=as_design,
                    source_page=None,
                    source_text=(
                        f"Calculated from Ms={chain.get('moment_governing_kn_m')} "
                        f"kN.m/m (ELS envelope) using σs=250, z=0.9d. "
                        f"Historical NC As={as_hist} cm²/m."
                    ),
                    historical_adopted_ferraillage=chain.get("historical_ferraillage"),
                ))
            design_input = dynamic_requirements
            design_source = "moment_chain_calculated"
        else:
            # Fallback to Phase 1 path
            design_input = calcs.as_required_by_section
            design_source = "nc_ii6_historical"

        results = size_sections(
            design_input,
            as_min_cm2_m=calcs.as_min_nc_cm2_m,
            h_m=geo.epaisseur,
            cover_m=cover_m,
            fc28_mpa=mat.fc28,
            fe_mpa=mat.fe,
        )

        # ---- group designed sections into drawable zones ------------------
        groups: Dict[str, List[FlexuralDesignResult]] = {
            "SUP": [], "INF": [], "LAT": []
        }
        for res in results:
            zone = self._zone_for_position(res.position, res.part)
            if zone:
                groups[zone].append(res)

        length_sup_inf = geo.largeur + 2 * cover_m if (
            geo.largeur and cover_m
        ) else None

        zones = []
        unresolved_sections = []
        for zone_id in ("SUP", "INF", "LAT"):
            members = sorted(
                groups[zone_id],
                key=lambda r: (r.as_required_cm2_m or 0.0),
                reverse=True,
            )
            if not members:
                continue
            gov = members[0]

            # Infeasible demand (no catalogue combination): the failure is
            # already reflected in all_sections_verified -> design_satisfied
            # False. No zone can be emitted without a selected bar.
            if not gov.diameter_mm or not gov.spacing_m:
                unresolved_sections.extend(r.section_id for r in members)
                continue

            member_ids = [r.section_id for r in members]

            if zone_id == "LAT":
                bar_length = geo.hauteur
            else:
                bar_length = length_sup_inf

            bars_per_ml = round(gov.bars_per_ml, 2)
            kg_per_m_bar = BAEL91.weight_per_meter(gov.diameter_mm)
            weight_per_ml = round(kg_per_m_bar * bar_length * bars_per_ml, 2)

            zones.append({
                "zone_id": zone_id,
                "position": zone_id,
                "description": (
                    f"{zone_id} layer - sections {', '.join(member_ids)} "
                    f"(governing: {gov.section_id})"
                ),
                # DXF/nomenclature compatibility fields.
                "bar_diameter_mm": gov.diameter_mm,
                "bar_count": bars_per_ml,
                "bar_length_m": round(bar_length, 3),
                # Per-metre engineering representation (audit req. 6).
                "quantity_basis": "per_metre_run",
                "spacing_m": gov.spacing_m,
                "bars_per_ml": bars_per_ml,
                "weight_kg_per_ml": weight_per_ml,
                "as_required_cm2_m": gov.as_required_cm2_m,
                "as_provided_cm2_m": gov.provided_cm2_m,
                "verification_status": (
                    "PASS" if gov.verification.get("satisfied") else "FAIL"
                ),
                "section_ids": member_ids,
                "source": (
                    f"As_required {gov.as_required_cm2_m} cm2/m <- NC table "
                    f"p.{gov.source_page} | selection HA{gov.diameter_mm}@"
                    f"{gov.spacing_m} m <- standard catalogue | provided "
                    f"{gov.provided_cm2_m} cm2/m"
                ),
            })

        # ---- shear verification -------------------------------------------
        shear = self._compute_shear_check(project_data, results)

        all_verified = all(
            r.verification.get("satisfied") for r in results
        )
        design_satisfied = bool(
            all_verified and shear.get("verdict") == "PASS"
        )

        schedule = {
            "project_id": project_data.project_id,
            "design_source": (
                f"moment-driven: {design_source} + catalogue sizing"
            ),
            "verification_basis": "section_wise_per_metre",
            "zones": zones,
            "summary": {
                "sections_evaluated": len(results),
                "all_sections_verified": all_verified,
                "unresolved_section_ids": unresolved_sections,
                "shear_verdict": shear.get("verdict"),
                # Cannot be true merely because total steel exceeds a
                # per-metre minimum: there is NO total-based comparison.
                "design_satisfied": design_satisfied,
                "total_weight_kg_per_ml_listed_zones": round(
                    sum(z["weight_kg_per_ml"] for z in zones), 2
                ),
                "weight_caveat": (
                    "Sum over listed single-layer zones only; wall count "
                    "and multi-nappe multiplication NOT applied (longueur "
                    "unknown - absolute totals intentionally omitted)."
                ),
                "concrete_class": BAEL91.concrete_class(mat.fc28),
                "steel_class": BAEL91.steel_class(mat.fe),
            },
        }

        eng_report = {
            "project_id": project_data.project_id,
            "timestamp": datetime.now().isoformat(),
            "status": "phase2_moment_driven",
            "validity_claim": (
                "Moment-driven sizing from ELS envelope. "
                "As_calculated from Ms/(σs×z). "
                "NOT yet fully validated against ELU or detailed arrangement."
            ),
            "design_source": design_source,
            "materials": calc_report["input"],
            "flexural_designs": [r.to_dict() for r in results],
            "moment_chain_summary": moment_chain_report.get(
                "comparison_summary"
            ) if moment_chain_report else None,
            "chain_discrepancy_classes": moment_chain_report.get(
                "chain_discrepancy_classes"
            ) if moment_chain_report else None,
            "shear_verification": shear,
            "assumptions": [
                "Bar catalogue (HA diameters x spacings) is an industry-"
                "standard assumption, independent of historical documents.",
                "Selection rule: minimal provided As >= requirement; ties "
                "-> larger spacing then smaller diameter.",
                "Quantities expressed per metre run (longueur unknown).",
                "Shear d_eff = epaisseur - cover - phi_governing/2.",
                "Moment-driven: σs=250 MPa (ELS fissuration préjudiciable), "
                "z=0.9d (BAEL simplified lever arm).",
            ],
            "missing_or_pending": [
                "ELU moment envelope (not present in NC; standard factors "
                "could reconstruct but not validated for this structure type).",
                "Detailed bar arrangement / renfort handling.",
                "geometry.longueur (blocks absolute quantities by design).",
                "DXF drawing style update (pending separate task).",
            ],
        }

        return schedule, eng_report

    def _compute_shear_check(
        self,
        project_data: ProjectData,
        flex_results: List[FlexuralDesignResult],
    ) -> Dict[str, Any]:
        """
        BAEL91 shear verification: tau_u <= tau_lim.

        tau_u recomputed as Qu/(b*d) on a 1 m strip with
        d = epaisseur - cover - phi/2 (phi of the governing inferior layer;
        falls back to the largest selected diameter).
        The NC-stated tau_u_max is carried alongside for cross-checking.
        """
        calcs = project_data.calculations
        geo = project_data.geometry
        mat = project_data.materials

        block: Dict[str, Any] = {
            "method": "BAEL91 A.5.1 - tau_u <= tau_lim",
            "qmax_t_ml": calcs.qmax_t_ml,
            "qmax_kn_m": calcs.qmax_kn_m,
            "tau_u_max_extracted_mpa": calcs.tau_u_max_mpa,
            "tau_lim_extracted_mpa": calcs.tau_lim_mpa,
            "provenance": {
                k: v for k, v in (calcs.provenance or {}).items()
                if k in ("qmax", "tau_u_max_mpa", "tau_lim_mpa")
            },
        }

        if (
            calcs.qmax_t_ml is None
            and calcs.tau_u_max_mpa is None
        ):
            block.update({
                "verdict": "NOT_EXTRACTED",
                "shear_reinforcement_required": None,
                "reason": "no shear data extracted from NC",
            })
            return block

        checks = []

        # Cross-check 1: extracted values against each other.
        if (
            calcs.tau_u_max_mpa is not None
            and calcs.tau_lim_mpa is not None
        ):
            ok = calcs.tau_u_max_mpa <= calcs.tau_lim_mpa
            checks.append({
                "check": "extracted_tau_u <= extracted_tau_lim",
                "tau_u_mpa": calcs.tau_u_max_mpa,
                "tau_lim_mpa": calcs.tau_lim_mpa,
                "pass": ok,
            })

        # Cross-check 2: recompute tau_u from Qmax with OUR geometry/d.
        if calcs.qmax_kn_m is not None and geo.epaisseur:
            inf_results = [
                r for r in flex_results
                if r.position and "inf" in (r.position or "").lower()
                and r.diameter_mm
            ]
            pool = inf_results or [
                r for r in flex_results if r.diameter_mm
            ]
            phi_mm = max(r.diameter_mm for r in pool) if pool else None
            cover_m = mat.enrobage / 100.0 if mat.enrobage else 0.0
            if phi_mm is not None:
                d_eff = geo.epaisseur - cover_m - phi_mm / 2000.0
                b_strip = 1.0
                tau_u_recomputed = round(
                    calcs.qmax_kn_m / (b_strip * d_eff) / 1000.0, 3
                )
                lim = calcs.tau_lim_mpa
                ok = (
                    tau_u_recomputed <= lim
                    if lim is not None else None
                )
                checks.append({
                    "check": "recomputed_tau_u <= tau_lim",
                    "formula": "tau_u = Qu / (b * d), Qu = qmax_kn_m",
                    "d_eff_m": round(d_eff, 4),
                    "phi_mm": phi_mm,
                    "phi_selection": (
                        "governing inferior layer" if inf_results
                        else "largest selected diameter (fallback)"
                    ),
                    "b_strip_m": b_strip,
                    "tau_u_recomputed_mpa": tau_u_recomputed,
                    "tau_lim_mpa": lim,
                    "pass": ok,
                })

        block["checks"] = checks
        evaluated = [c for c in checks if c.get("pass") is not None]
        verdict = (
            "PASS" if evaluated and all(c["pass"] for c in evaluated)
            else ("FAIL" if evaluated else "NOT_EVALUATED")
        )
        block["verdict"] = verdict
        block["shear_reinforcement_required"] = (
            None if verdict != "FAIL" else True
        )
        if verdict == "PASS":
            block["shear_reinforcement_required"] = False
            block["basis"] = (
                "BAEL91 A.5.2,2: tau_u <= tau_lim (no reprise de "
                "betonnage) -> no calculated shear reinforcement"
            )
        return block

    def _write_engineering_report(self, eng_report: Dict, artifact_dir: Path):
        """Persist engineering_calculation_report.json."""
        filepath = artifact_dir / "engineering_calculation_report.json"
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(eng_report, f, indent=2, ensure_ascii=False, default=str)
        print(f"  Saved: {filepath}")

    def _generate_dxf(
        self,
        project_data: ProjectData,
        schedule: Dict,
        artifact_dir: Path,
    ) -> Path:
        """Generate reinforcement drawing as DXF."""
        geo = project_data.geometry
        mat = project_data.materials

        dxf_path = artifact_dir / "generated_ferraillage.dxf"

        generator = DalotDXFGenerator()

        dalot_params = {
            "largeur": geo.largeur,
            "hauteur": geo.hauteur,
            "epaisseur": geo.epaisseur,
            "enrobage": mat.enrobage,
        }

        generator.generate_dxf(
            str(dxf_path),
            dalot_params,
            schedule,
        )

        return dxf_path

    def _generate_nomenclature(
        self,
        project_data: ProjectData,
        schedule: Dict,
        artifact_dir: Path,
    ) -> Path:
        """Generate steel nomenclature as Excel."""
        nom_path = artifact_dir / "nomenclature.xlsx"

        geo = project_data.geometry
        mat = project_data.materials

        nomenclature = NomenclatureGenerator()

        for zone in schedule["zones"]:
            nomenclature.add_rebar(
                repere=f"HA{zone['bar_diameter_mm']}-{zone['zone_id']}",
                diameter=zone["bar_diameter_mm"],
                length=zone["bar_length_m"],
                count=zone["bar_count"],
            )

        title = (
            f"Nomenclature Ferraille - {project_data.project_id} "
            f"(quantites par metre lineaire)"
        )
        nomenclature.generate_excel(str(nom_path), title)

        return nom_path

    def _validate_against_historical(
        self,
        project_data: ProjectData,
        schedule: Dict,
        eng_report: Dict,
        project_record: Dict,
    ) -> Dict:
        """
        Validation against historical references.

        Two independent layers:
        1. NC adopted solution (section II.6) - HISTORICAL REFERENCE ONLY.
           Same unit basis: generated As_provided [cm2/m] vs NC As_required
           and the adopted arrangement text, per section. This works even
           when the FR is scanned.
        2. Historical FR drawing - evaluation reference; requires OCR when
           scanned (currently all corpus FRs are scanned).
        """
        validation = {
            "project_id": project_data.project_id,
            "has_historical_fr": bool(project_record.get("fr_file")),
            "historical_fr_scanned": None,
            "comparison": None,
            "status": "pending",
        }

        # ---- layer 1: NC adopted solution as historical reference --------
        designs = eng_report.get("flexural_designs", [])
        per_section = []
        for d in designs:
            src = d.get("extracted_input", {})
            prov = d.get("provenance_detail", {}).get("source", {})
            per_section.append({
                "section_id": d["section_id"],
                "nc_as_required_cm2_m": src.get("as_required_cm2_m"),
                "generated_as_provided_cm2_m": d.get(
                    "provided_reinforcement", {}
                ).get("as_provided_cm2_m"),
                "covers_demand": (
                    d.get("verification", {}).get("checks", {})
                    .get("vs_required", {}).get("status")
                ),
                "nc_adopted_ferraillage_historical": src.get(
                    "historical_adopted_ferraillage"
                ),
                "generated_selection": (
                    f"HA{d.get('design_decision', {}).get('diameter_mm')}"
                    f"@{d.get('design_decision', {}).get('spacing_m')} m"
                ),
                "source_page": prov.get("page"),
            })

        validation["historical_adopted_reference"] = {
            "role": (
                "HISTORICAL REFERENCE ONLY - never a design input "
                "(audit requirement 1)"
            ),
            "unit_basis": "cm2_per_metre_width",
            "per_section": per_section,
        }

        # ---- layer 2: historical FR drawing ------------------------------
        if not project_record.get("fr_file"):
            validation["status"] = "no_historical_fr"
            return validation

        if not project_data.fr_extracted:
            validation["status"] = "fr_extraction_failed"
            return validation

        validation["historical_fr_scanned"] = project_data.fr_extracted.is_scanned

        if project_data.fr_extracted.is_scanned:
            validation["status"] = "scanned_fr_not_comparable"
            validation["comparison"] = {
                "note": (
                    "Historical FR is scanned. "
                    "Text-based comparison not possible without OCR."
                ),
                "generated_schedule_summary": schedule["summary"],
            }
            return validation

        if not project_data.reinforcement or not project_data.reinforcement.bars:
            validation["status"] = "no_historical_bars_extracted"
            return validation

        hist_bars = project_data.reinforcement.bars
        gen_zones = schedule.get("zones", [])

        hist_by_diameter = {}
        for b in hist_bars:
            if b.diameter is not None:
                hist_by_diameter.setdefault(b.diameter, []).append(b)

        gen_by_diameter = {}
        for z in gen_zones:
            d = z["bar_diameter_mm"]
            gen_by_diameter.setdefault(d, []).append(z)

        all_diameters = sorted(set(list(hist_by_diameter.keys()) + list(gen_by_diameter.keys())))

        per_diameter = []
        for d in all_diameters:
            h_count = len(hist_by_diameter.get(d, []))
            g_zones = gen_by_diameter.get(d, [])
            # Generated counts are PER METRE RUN - never comparable to the
            # historical ABSOLUTE bar counts (audit requirement 6).
            g_per_ml = round(
                sum(z.get("bars_per_ml", 0) or z["bar_count"] for z in g_zones), 2
            )

            h_spacing_values = [b.spacing for b in hist_by_diameter.get(d, []) if b.spacing is not None]
            h_avg_spacing = round(sum(h_spacing_values) / len(h_spacing_values), 4) if h_spacing_values else None

            g_spacing_values = [z["spacing_m"] for z in g_zones if z.get("spacing_m")]
            g_avg_spacing = round(sum(g_spacing_values) / len(g_spacing_values), 4) if g_spacing_values else None

            per_diameter.append({
                "diameter_mm": d,
                "historical_bar_count_absolute": h_count,
                "generated_bars_per_ml": g_per_ml,
                "count_comparison": "not_evaluated (absolute vs per-metre basis)",
                "historical_avg_spacing_m": h_avg_spacing,
                "generated_avg_spacing_m": g_avg_spacing,
                "spacing_match": (
                    abs(h_avg_spacing - g_avg_spacing) < 0.02
                    if h_avg_spacing and g_avg_spacing
                    else None
                ),
            })

        validation["comparison"] = {
            "comparison_basis_note": (
                "Historical FR bar counts are absolute; generated quantities "
                "are per metre run (geometry.longueur unknown). Absolute "
                "count equality is intentionally NOT evaluated."
            ),
            "per_diameter": per_diameter,
            "diameters_in_historical": sorted(hist_by_diameter.keys()),
            "diameters_in_generated": sorted(gen_by_diameter.keys()),
            "diameter_set_match": sorted(hist_by_diameter.keys()) == sorted(gen_by_diameter.keys()),
            "generated_schedule_summary": schedule["summary"],
        }
        validation["status"] = "compared"

        return validation

    def _save_pipeline_output(self, result: Dict, artifact_dir: Path):
        """Save pipeline output to artifact directory."""
        output = {
            "project_id": result["project_id"],
            "timestamp": datetime.now().isoformat(),
            "engineering_validity_claim": (
                "Phase 2 moment-driven sizing; As calculated from "
                "ELS envelope × σs/ziprofile. NOT claimed fully "
                "engineering-valid (ELU envelope and detailed arrangement pending)."
            ),
            "calculation_report": result["calculation_report"],
            "reinforcement_schedule": result["reinforcement_schedule"],
            # Requirement 7: shear verification must appear explicitly.
            "shear_verification": result.get("shear_verification"),
            "engineering_report_path": str(
                artifact_dir / "engineering_calculation_report.json"
            ),
            "dxf_path": result["dxf_path"],
            "nomenclature_path": result["nomenclature_path"],
            "validation_report": result["validation_report"],
            "error": result["error"],
        }

        filepath = artifact_dir / "pipeline_output.json"
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(output, f, indent=2, ensure_ascii=False)
        print(f"  Saved: {filepath}")
