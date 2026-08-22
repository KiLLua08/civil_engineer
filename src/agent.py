"""
agent.py - Civil Engineering Automation Pipeline

Single-project pipeline:
  CO + NC -> engineering model -> calculations -> reinforcement design
  -> generated FR -> DXF -> nomenclature -> validation

No fake engineering fallbacks. No sample documents.
If required data is missing, generation stops with a clear error.
"""
import json
from typing import Dict, Optional
from pathlib import Path
from datetime import datetime

from .dataset_index import build_dataset_index
from .extractor import ProjectExtractor
from .schema import ProjectData
from .engineering_calc import StructuralCalc, FerraillageValidator, BAEL91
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

        print("[STEP 2] Performing engineering calculations...")
        calc_report = self._run_calculations(project_data)
        result["calculation_report"] = calc_report

        print("[STEP 3] Designing reinforcement...")
        schedule = self._design_reinforcement(project_data, calc_report)
        result["reinforcement_schedule"] = schedule

        artifact_dir = self.output_dir / "artifacts" / project_id.replace(".", "_")
        artifact_dir.mkdir(parents=True, exist_ok=True)

        print("[STEP 4] Generating DXF drawing...")
        dxf_path = self._generate_dxf(project_data, schedule, artifact_dir)
        result["dxf_path"] = str(dxf_path)

        print("[STEP 5] Generating nomenclature...")
        nom_path = self._generate_nomenclature(project_data, schedule, artifact_dir)
        result["nomenclature_path"] = str(nom_path)

        print("[STEP 6] Validating against historical FR...")
        validation = self._validate_against_historical(
            project_data, schedule, project_record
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
        """Run deterministic BAEL91 engineering calculations."""
        geo = project_data.geometry
        mat = project_data.materials
        calcs = project_data.calculations

        calc = StructuralCalc(
            fc28=mat.fc28,
            fe=mat.fe,
            enrobage=mat.enrobage
        )

        reinforcement_calc = calc.calculate_dalot_reinforcement(
            largeur=geo.largeur,
            hauteur=geo.hauteur,
            epaisseur=geo.epaisseur,
            spacing=0.20,
            diameter=10
        )

        report = {
            "input": {
                "largeur_m": geo.largeur,
                "hauteur_m": geo.hauteur,
                "epaisseur_m": geo.epaisseur,
                "fc28_mpa": mat.fc28,
                "fe_mpa": mat.fe,
                "enrobage_cm": mat.enrobage,
            },
            "reinforcement_calc": reinforcement_calc,
            "shear_check": None,
            "design_parameters": {
                "concrete_class": BAEL91.concrete_class(mat.fc28),
                "steel_class": BAEL91.steel_class(mat.fe),
                "fcd_mpa": round(BAEL91.design_concrete(mat.fc28), 2),
                "fyd_mpa": round(BAEL91.design_steel(mat.fe), 2),
                "smin_ratio": round(BAEL91.min_reinforcement_ratio(mat.fc28, mat.fe), 4),
            },
            "source": "BAEL91 deterministic calculation",
        }

        if calcs and calcs.tau_max and calcs.tau_lim:
            report["shear_check"] = calc.verify_shear(
                calcs.tau_max, calcs.tau_lim, calcs.qmax or 0.0
            )

        return report

    def _design_reinforcement(
        self, project_data: ProjectData, calc_report: Dict
    ) -> Dict:
        """
        Generate reinforcement schedule from calculation results.

        Every decision must have a source:
        - extracted from NC
        - derived by engineering calculation
        - minimum reinforcement rule
        - geometric constraint
        """
        geo = project_data.geometry
        mat = project_data.materials
        reinf_calc = calc_report["reinforcement_calc"]
        design = calc_report["design_parameters"]

        schedule = {
            "project_id": project_data.project_id,
            "design_source": "BAEL91 deterministic calculation",
            "zones": [],
            "summary": {},
        }

        zones = [
            {
                "zone_id": "SUP",
                "description": "Reinforcement superieure (dalot)",
                "position": "SUP",
                "bar_diameter_mm": reinf_calc["sup"]["diameter"],
                "bar_count": reinf_calc["sup"]["nb"],
                "bar_length_m": reinf_calc["sup"]["length"],
                "spacing_m": geo.largeur / reinf_calc["sup"]["nb"] if reinf_calc["sup"]["nb"] > 0 else 0,
                "area_cm2": round(reinf_calc["sup"]["area"], 2),
                "weight_kg": round(reinf_calc["sup"]["weight"], 2),
                "source": "BAEL91 calculation - sup reinforcement",
            },
            {
                "zone_id": "INF",
                "description": "Reinforcement inferieure (dalot)",
                "position": "INF",
                "bar_diameter_mm": reinf_calc["inf"]["diameter"],
                "bar_count": reinf_calc["inf"]["nb"],
                "bar_length_m": reinf_calc["inf"]["length"],
                "spacing_m": geo.largeur / reinf_calc["inf"]["nb"] if reinf_calc["inf"]["nb"] > 0 else 0,
                "area_cm2": round(reinf_calc["inf"]["area"], 2),
                "weight_kg": round(reinf_calc["inf"]["weight"], 2),
                "source": "BAEL91 calculation - inf reinforcement",
            },
            {
                "zone_id": "LAT",
                "description": "Reinforcement laterale (dalot)",
                "position": "LAT",
                "bar_diameter_mm": reinf_calc["lateral"]["diameter"],
                "bar_count": reinf_calc["lateral"]["nb"],
                "bar_length_m": reinf_calc["lateral"]["length"],
                "spacing_m": geo.hauteur / reinf_calc["lateral"]["nb"] if reinf_calc["lateral"]["nb"] > 0 else 0,
                "area_cm2": round(reinf_calc["lateral"]["area"], 2),
                "weight_kg": round(reinf_calc["lateral"]["weight"], 2),
                "source": "BAEL91 calculation - lateral reinforcement",
            },
        ]

        schedule["zones"] = zones

        schedule["summary"] = {
            "total_bars": sum(z["bar_count"] for z in zones),
            "total_area_cm2": round(reinf_calc["total_area"], 2),
            "total_weight_kg": round(reinf_calc["total_weight"], 2),
            "as_min_required_cm2": round(reinf_calc["as_min_required"], 2),
            "design_satisfied": reinf_calc["total_area"] >= reinf_calc["as_min_required"],
            "concrete_class": design["concrete_class"],
            "steel_class": design["steel_class"],
        }

        return schedule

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

        title = f"Nomenclature Ferraille - {project_data.project_id}"
        nomenclature.generate_excel(str(nom_path), title)

        return nom_path

    def _validate_against_historical(
        self,
        project_data: ProjectData,
        schedule: Dict,
        project_record: Dict,
    ) -> Dict:
        """
        Compare generated reinforcement against historical FR.

        The historical FR is evaluation reference only.
        For scanned FR files, comparison is limited to what's available.
        """
        validation = {
            "project_id": project_data.project_id,
            "has_historical_fr": bool(project_record.get("fr_file")),
            "historical_fr_scanned": None,
            "comparison": None,
            "status": "pending",
        }

        if not project_record.get("fr_file"):
            validation["status"] = "no_historical_fr"
            return validation

        if project_data.fr_extracted:
            validation["historical_fr_scanned"] = project_data.fr_extracted.is_scanned

            if project_data.fr_extracted.is_scanned:
                validation["status"] = "scanned_fr_not_comparable"
                validation["comparison"] = {
                    "note": (
                        "Historical FR is scanned. "
                        "Text-based comparison not possible without OCR."
                    )
                }
                return validation

            if project_data.reinforcement and project_data.reinforcement.bars:
                generated_bars = schedule["summary"]["total_bars"]
                historical_bars = len(project_data.reinforcement.bars)
                validation["comparison"] = {
                    "generated_bar_count": generated_bars,
                    "historical_bar_count": historical_bars,
                    "bar_count_match": generated_bars == historical_bars,
                }
                validation["status"] = "compared"
            else:
                validation["status"] = "no_historical_bars_extracted"
        else:
            validation["status"] = "fr_extraction_failed"

        return validation

    def _save_pipeline_output(self, result: Dict, artifact_dir: Path):
        """Save pipeline output to artifact directory."""
        output = {
            "project_id": result["project_id"],
            "timestamp": datetime.now().isoformat(),
            "calculation_report": result["calculation_report"],
            "reinforcement_schedule": result["reinforcement_schedule"],
            "dxf_path": result["dxf_path"],
            "nomenclature_path": result["nomenclature_path"],
            "validation_report": result["validation_report"],
            "error": result["error"],
        }

        filepath = artifact_dir / "pipeline_output.json"
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(output, f, indent=2, ensure_ascii=False)
        print(f"  Saved: {filepath}")
