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
class Calculations:
    tau_max: Optional[float] = None
    tau_lim: Optional[float] = None
    qmax: Optional[float] = None
    as_min: Optional[float] = None
    as_max: Optional[float] = None
    mu: Optional[float] = None
    description: Optional[str] = None
    source_page: Optional[int] = None
    source_text: Optional[str] = None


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
