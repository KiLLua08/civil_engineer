"""
ferraillage_generator.py - DXF + Excel Generator
Generates: ferraillage.dxf + nomenclature.xlsx

DXF drawing layout (all coordinates in meters):
  - Left:  PLAN VIEW  at origin (10, 10)
  - Right: SECTION VIEW
  - Title block above plan view
  - Dimensions below/left of each view
  - Callout labels for SUP / INF / LAT bars
  - Nomenclature table right of section view

All TEXT entities use style "ENG" mapped to the Arial font so glyphs
render correctly in AutoCAD (no garbled characters).
"""
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import ezdxf
from ezdxf.enums import TextEntityAlignment
from ezdxf.math import Vec2

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class DrawingConfig:
    """Configuration for DXF drawing"""
    origin_x: float = 10.0
    origin_y: float = 10.0
    section_gap: float = 15.0
    title_height: float = 5.0
    subtitle_height: float = 3.0
    label_height: float = 1.2
    table_text_height: float = 1.0
    dim_text_height: float = 0.8
    arrow_size: float = 0.4
    hatch_spacing: float = 0.25
    text_style: str = "ENG"
    text_font: str = "Arial"
    dim_style: str = "CIVIL"
    dxf_version: str = "R2010"


LAYERS: Dict[str, Dict] = {
    "CONCRETE": {"color": 7, "lineweight": 50},
    "REINFORCEMENT": {"color": 1, "lineweight": 70},
    "DIMENSIONS": {"color": 5, "lineweight": 25},
    "TEXT": {"color": 7, "lineweight": 25},
    "NOMENCLATURE": {"color": 7, "lineweight": 25},
}


def _clip_segment(p1: Tuple[float, float], p2: Tuple[float, float],
                  x0: float, y0: float, x1: float, y1: float):
    """Liang-Barsky clipping of segment p1-p2 against rectangle."""
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    t0, t1 = 0.0, 1.0
    checks = ((-dx, p1[0] - x0), (dx, x1 - p1[0]),
              (-dy, p1[1] - y0), (dy, y1 - p1[1]))
    for p, q in checks:
        if p == 0:
            if q < 0:
                return None
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return None
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return None
                if r < t1:
                    t1 = r
    return ((p1[0] + t0 * dx, p1[1] + t0 * dy),
            (p1[0] + t1 * dx, p1[1] + t1 * dy))


def _hatch_rect(msp, x0: float, y0: float, w: float, h: float,
                spacing: float = 0.25):
    """Draw 45-degree diagonal hatch lines inside a rectangle band."""
    if w <= 0 or h <= 0:
        return
    span = math.hypot(w, h)
    k = -(h)
    while k <= w + h:
        start = (x0 + k - span, y0 - span)
        end = (x0 + k + span, y0 + span)
        seg = _clip_segment(start, end, x0, y0, x0 + w, y0 + h)
        if seg is not None:
            msp.add_line(seg[0], seg[1],
                         dxfattribs={"layer": "CONCRETE", "lineweight": 13})
        k += spacing


# ---------------------------------------------------------------------------
# DXF Generator
# ---------------------------------------------------------------------------

class DalotDXFGenerator:
    """Main DXF generator for dalot ferraillage (plan de ferraillage)."""

    def __init__(self, config: Optional[DrawingConfig] = None):
        self.config = config or DrawingConfig()

    # -- document setup -----------------------------------------------------

    def _create_document(self):
        doc = ezdxf.new(self.config.dxf_version, setup=True)
        self._create_layers(doc)
        self._create_text_style(doc)
        self._create_dim_style(doc)
        return doc

    def _create_layers(self, doc):
        """Create all layers in DXF document."""
        for name, attrs in LAYERS.items():
            if name not in doc.layers:
                doc.layers.add(
                    name,
                    color=attrs.get("color", 7),
                    lineweight=attrs.get("lineweight", 25),
                )

    def _create_text_style(self, doc):
        """TEXT style 'ENG' mapped to Arial (fixes garbled glyphs)."""
        style_name = self.config.text_style
        font = self.config.text_font
        if style_name in doc.styles:
            doc.styles.get(style_name).dxf.font = font
        else:
            doc.styles.add(style_name, font=font)

    def _create_dim_style(self, doc):
        """Dimension style with Arial text and closed filled arrows."""
        name = self.config.dim_style
        attribs = {
            "dimtxsty": self.config.text_style,
            "dimtxt": self.config.dim_text_height,
            "dimasz": self.config.arrow_size,
            "dimexe": 0.2,
            "dimexo": 0.1,
            "dimgap": 0.3,
            "dimdec": 2,
            "dimclrt": 7,
            "dimclrd": 5,
            "dimclre": 5,
        }
        if name in doc.dimstyles:
            dimstyle = doc.dimstyles.get(name)
            for key, value in attribs.items():
                setattr(dimstyle.dxf, key, value)
        else:
            doc.dimstyles.new(name, dxfattribs=attribs)

    def _add_text(self, msp, text: str, insert: Tuple[float, float],
                  height: float, layer: str = "TEXT",
                  align: str = "LEFT"):
        align_map = {
            "LEFT": TextEntityAlignment.LEFT,
            "MIDDLE_CENTER": TextEntityAlignment.MIDDLE_CENTER,
            "TOP_LEFT": TextEntityAlignment.TOP_LEFT,
        }
        entity = msp.add_text(text, dxfattribs={
            "style": self.config.text_style,
            "height": height,
            "layer": layer,
        })
        entity.set_placement(
            insert, align=align_map.get(align, TextEntityAlignment.LEFT)
        )
        return entity

    # -- parameter resolution -------------------------------------------------

    def _resolve_enrobage_m(self, dalot_params: Dict, extra: Dict) -> float:
        """Normalize cover to meters (accepts cm values > 0.5)."""
        raw = dalot_params.get("enrobage")
        if raw is None:
            raw = extra.get("enrobage")
        try:
            value = float(raw) if raw is not None else 0.04
        except (TypeError, ValueError):
            value = 0.04
        if value > 0.5:
            value = value / 100.0
        return max(value, 0.01)

    def _derived_zones(self, largeur: float, hauteur: float,
                       epaisseur: float, spacing: float,
                       diameter: int, length_sup_inf: float) -> List[Dict]:
        """Build zones from geometry when no schedule zones are supplied."""
        nb_sup = math.ceil((largeur + 2 * epaisseur) / spacing) + 1
        nb_inf = math.ceil((largeur + 2 * epaisseur) / spacing) + 1
        nb_lat = math.ceil(hauteur / spacing) + 1
        return [
            {
                "zone_id": "SUP",
                "position": "SUP",
                "description": "Reinforcement superieure (dalot)",
                "bar_diameter_mm": diameter,
                "bar_count": nb_sup,
                "bar_length_m": length_sup_inf,
            },
            {
                "zone_id": "INF",
                "position": "INF",
                "description": "Reinforcement inferieure (dalot)",
                "bar_diameter_mm": diameter,
                "bar_count": nb_inf,
                "bar_length_m": length_sup_inf,
            },
            {
                "zone_id": "LAT",
                "position": "LAT",
                "description": "Reinforcement laterale (dalot)",
                "bar_diameter_mm": diameter,
                "bar_count": nb_lat,
                "bar_length_m": hauteur,
            },
        ]

    def _resolve_zones(self, dalot_params: Dict,
                       reinforcement_schedule: Dict) -> List[Dict]:
        """
        Accept either a full reinforcement schedule
        ({'zones': [...], 'summary': {...}}) or legacy reinforcement
        parameters ({'spacing', 'HA_diameter', 'enrobage'}).
        """
        largeur = float(dalot_params["largeur"])
        hauteur = float(dalot_params["hauteur"])
        epaisseur = float(dalot_params["epaisseur"])
        enrobage = self._resolve_enrobage_m(dalot_params,
                                            reinforcement_schedule)
        length_sup_inf = largeur + 2 * enrobage

        zones = reinforcement_schedule.get("zones") or []
        resolved: List[Dict] = []
        for zone in zones:
            zone_id = zone.get("zone_id") or zone.get("position") or "?"
            resolved.append({
                "zone_id": zone_id,
                "position": zone.get("position", zone_id),
                "description": zone.get("description", ""),
                "bar_diameter_mm": int(zone.get("bar_diameter_mm",
                                                zone.get("diameter", 10))),
                "bar_count": int(zone.get("bar_count", zone.get("nb", 1))
                                 or 1),
                "bar_length_m": float(zone.get("bar_length_m",
                                               zone.get("length", 0.0))
                                      or 0.0),
            })

        if not resolved:
            spacing = float(reinforcement_schedule.get("spacing", 0.20)
                            or 0.20)
            diameter = int(reinforcement_schedule.get("HA_diameter", 10)
                           or 10)
            resolved = self._derived_zones(
                largeur, hauteur, epaisseur, spacing, diameter,
                length_sup_inf
            )
        return resolved

    # -- view drawing ---------------------------------------------------------

    def _draw_plan_view(self, msp, ox: float, oy: float,
                        largeur: float, hauteur: float,
                        epaisseur: float, sup_zone: Dict,
                        inf_zone: Dict):
        """Plan view: outline, wall hatch, SUP/INF bars, axis lines."""
        ix0, iy0 = ox + epaisseur, oy + epaisseur
        ix1, iy1 = ox + largeur - epaisseur, oy + hauteur - epaisseur

        msp.add_lwpolyline(
            [(ox, oy), (ox + largeur, oy),
             (ox + largeur, oy + hauteur), (ox, oy + hauteur)],
            close=True,
            dxfattribs={"layer": "CONCRETE"},
        )
        msp.add_lwpolyline(
            [(ix0, iy0), (ix1, iy0), (ix1, iy1), (ix0, iy1)],
            close=True,
            dxfattribs={"layer": "CONCRETE", "lineweight": 25},
        )

        step = min(self.config.hatch_spacing, max(epaisseur * 0.8, 0.05))
        self._hatch_band(msp, ox, oy, largeur, epaisseur, step)
        self._hatch_band(msp, ox, oy + hauteur - epaisseur,
                         largeur, epaisseur, step)
        self._hatch_band(msp, ox, iy0, epaisseur, iy1 - iy0, step)
        self._hatch_band(msp, ix1, iy0, epaisseur, iy1 - iy0, step)

        cx = ox + largeur / 2.0
        cy = oy + hauteur / 2.0
        over = 1.5
        for p1, p2 in (
            ((ox - over, cy), (ox + largeur + over, cy)),
            ((cx, oy - over), (cx, oy + hauteur + over)),
        ):
            msp.add_line(p1, p2, dxfattribs={
                "layer": "DIMENSIONS",
                "linetype": "CENTER",
                "lineweight": 13,
            })

        nb_sup = max(int(sup_zone["bar_count"]), 1)
        y_start, y_end = iy0, iy1 if iy1 > iy0 else oy + hauteur
        for i in range(nb_sup):
            y = y_start + (i + 1) * (y_end - y_start) / (nb_sup + 1)
            msp.add_line((ix0, y), (ix1, y), dxfattribs={
                "layer": "REINFORCEMENT", "lineweight": 70,
            })

        nb_inf = max(int(inf_zone["bar_count"]), 1)
        x_start, x_end = ix0, ix1 if ix1 > ix0 else ox + largeur
        for i in range(nb_inf):
            x = x_start + (i + 1) * (x_end - x_start) / (nb_inf + 1)
            msp.add_line((x, y_start), (x, y_end), dxfattribs={
                "layer": "REINFORCEMENT", "lineweight": 70,
            })

    def _hatch_band(self, msp, x0: float, y0: float, w: float, h: float,
                    spacing: float):
        """45-degree hatch lines inside one wall band."""
        _hatch_rect(msp, x0, y0, w, h, spacing)

    def _draw_section_view(self, msp, sx: float, sy: float,
                           largeur: float, hauteur: float,
                           epaisseur: float, zones_by_id: Dict[str, Dict]):
        """Section view: outline, hatch, rebar dots in cross-section."""
        ix0, iy0 = sx + epaisseur, sy + epaisseur
        ix1, iy1 = sx + largeur - epaisseur, sy + hauteur - epaisseur

        msp.add_lwpolyline(
            [(sx, sy), (sx + largeur, sy),
             (sx + largeur, sy + hauteur), (sx, sy + hauteur)],
            close=True,
            dxfattribs={"layer": "CONCRETE"},
        )
        msp.add_lwpolyline(
            [(ix0, iy0), (ix1, iy0), (ix1, iy1), (ix0, iy1)],
            close=True,
            dxfattribs={"layer": "CONCRETE", "lineweight": 25},
        )

        step = min(self.config.hatch_spacing, max(epaisseur * 0.8, 0.05))
        self._hatch_band(msp, sx, sy, largeur, epaisseur, step)
        self._hatch_band(msp, sx, sy + hauteur - epaisseur,
                         largeur, epaisseur, step)
        self._hatch_band(msp, sx, iy0, epaisseur, iy1 - iy0, step)
        self._hatch_band(msp, ix1, iy0, epaisseur, iy1 - iy0, step)

        radius = lambda zone: zone["bar_diameter_mm"] / 200.0

        inf_zone = zones_by_id.get("INF")
        sup_zone = zones_by_id.get("SUP")
        lat_zone = zones_by_id.get("LAT")

        def dot(cx: float, cy: float, radius_value: float):
            msp.add_circle(
                (cx, cy), radius_value,
                dxfattribs={
                    "layer": "REINFORCEMENT",
                    "lineweight": 35,
                },
            )

        if inf_zone:
            r = radius(inf_zone)
            n = max(int(inf_zone["bar_count"]), 1)
            y = sy + epaisseur / 2.0
            span = (ix1 - ix0) if ix1 > ix0 else largeur
            for i in range(n):
                x = ix0 + (i + 1) * span / (n + 1)
                dot(x, y, r)

        if sup_zone:
            r = radius(sup_zone)
            n = max(int(sup_zone["bar_count"]), 1)
            y = sy + hauteur - epaisseur / 2.0
            span = (ix1 - ix0) if ix1 > ix0 else largeur
            for i in range(n):
                x = ix0 + (i + 1) * span / (n + 1)
                dot(x, y, r)

        if lat_zone:
            r = radius(lat_zone)
            n = max(int(lat_zone["bar_count"]), 1)
            span = (iy1 - iy0) if iy1 > iy0 else hauteur
            xs = [sx + epaisseur / 2.0, sx + largeur - epaisseur / 2.0]
            for x in xs:
                for i in range(n):
                    y = iy0 + (i + 1) * span / (n + 1)
                    dot(x, y, r)

    # -- dimensions -------------------------------------------------------------

    def _add_linear_dim(self, msp, p1: Tuple[float, float],
                        p2: Tuple[float, float], base: Tuple[float, float],
                        value: float, angle: float = 0.0):
        dim = msp.add_linear_dim(
            base=base,
            p1=p1,
            p2=p2,
            angle=angle,
            text=f"{value:.2f} m",
            dimstyle=self.config.dim_style,
            dxfattribs={"layer": "DIMENSIONS"},
        )
        dim.render()

    # -- annotations --------------------------------------------------------------

    def _draw_title_block(self, msp, ox: float, top_y: float,
                          dalot_params: Dict):
        largeur = float(dalot_params["largeur"])
        hauteur = float(dalot_params["hauteur"])
        epaisseur = float(dalot_params["epaisseur"])

        self._add_text(
            msp, "PLAN DE FERRAILLAGE - DALOT",
            (ox, top_y + 4.0), self.config.title_height,
            layer="TEXT", align="LEFT",
        )
        subtitle = (
            f"{largeur:.2f} x {hauteur:.2f} m"
            f" - e = {epaisseur:.2f} m"
        )
        self._add_text(
            msp, subtitle, (ox, top_y + 2.0),
            self.config.subtitle_height,
            layer="TEXT", align="LEFT",
        )

    def _draw_callouts(self, msp, plan_origin: Tuple[float, float],
                       section_origin: Tuple[float, float],
                       largeur: float, hauteur: float,
                       zones_by_id: Dict[str, Dict]):
        """Callout labels with leader lines to their bars."""
        ox, oy = plan_origin
        sx, sy = section_origin

        sup_zone = zones_by_id.get("SUP")
        inf_zone = zones_by_id.get("INF")
        lat_zone = zones_by_id.get("LAT")

        if sup_zone:
            label = (f"HA{sup_zone['bar_diameter_mm']}-SUP"
                     f" - {sup_zone['bar_count']} bars")
            insert = (ox + largeur + 1.0, oy + hauteur * 0.75)
            target = (ox + largeur * 0.5, oy + hauteur * 0.85)
            msp.add_line(insert, target, dxfattribs={"layer": "TEXT"})
            self._add_text(msp, label, insert, self.config.label_height)

        if inf_zone:
            label = (f"HA{inf_zone['bar_diameter_mm']}-INF"
                     f" - {inf_zone['bar_count']} bars")
            insert = (ox + largeur + 1.0, oy + hauteur * 0.25)
            target = (ox + largeur * 0.5, oy + hauteur * 0.15)
            msp.add_line(insert, target, dxfattribs={"layer": "TEXT"})
            self._add_text(msp, label, insert, self.config.label_height)

        if lat_zone:
            label = (f"HA{lat_zone['bar_diameter_mm']}-LAT"
                     f" - {lat_zone['bar_count']} bars")
            insert = (sx + largeur + 1.0, sy + hauteur * 0.5)
            target = (sx + largeur - 0.3, sy + hauteur * 0.5)
            msp.add_line(insert, target, dxfattribs={"layer": "TEXT"})
            self._add_text(msp, label, insert, self.config.label_height)

    def _draw_nomenclature_table(self, msp, origin: Tuple[float, float],
                                 zones: List[Dict], summary: Dict):
        """Nomenclature table on the NOMENCLATURE layer."""
        x0, y_top = origin
        col_widths = [6.0, 5.0, 5.0, 4.0]
        row_height = 2.0
        headers = ["Repere", "Diametre (mm)", "Longueur (m)", "Nombre"]

        col_x = [x0]
        for w in col_widths:
            col_x.append(col_x[-1] + w)
        total_w = col_x[-1] - x0

        def hline(y):
            msp.add_line((x0, y), (x0 + total_w, y),
                         dxfattribs={"layer": "NOMENCLATURE"})

        def vline(x, y0, y1):
            msp.add_line((x, y0), (x, y1),
                         dxfattribs={"layer": "NOMENCLATURE"})

        rows: List[List[str]] = []
        for zone in zones:
            repere = f"HA{zone['bar_diameter_mm']}-{zone['zone_id']}"
            rows.append([
                repere,
                f"{zone['bar_diameter_mm']}",
                f"{zone['bar_length_m']:.2f}",
                f"{zone['bar_count']}",
            ])
        rows.append(["TOTAL", "-", "-", str(summary["total_bars"])])

        y = y_top
        hline(y)
        for r_idx, row in enumerate(rows):
            y -= row_height
            hline(y)
            for c_idx in range(len(row) + 1):
                vline(col_x[c_idx], y, y + row_height)
            for c_idx, cell in enumerate(row):
                tx = col_x[c_idx] + 0.4
                ty = y + row_height / 2.0
                self._add_text(
                    msp, cell, (tx, ty), self.config.table_text_height,
                    layer="NOMENCLATURE",
                    align="MIDDLE_CENTER" if c_idx else "LEFT",
                )
        for c_idx in range(len(headers) + 1):
            vline(col_x[c_idx], y_top - row_height * len(rows), y_top)

        header_y = y_top - row_height / 2.0
        for c_idx, head in enumerate(headers):
            self._add_text(
                msp, head, (col_x[c_idx] + 0.4, header_y),
                self.config.table_text_height,
                layer="NOMENCLATURE",
                align="MIDDLE_CENTER" if c_idx else "LEFT",
            )

    # -- public API -----------------------------------------------------------------

    def generate_dxf(self, output_path: str, dalot_params: Dict,
                     reinforcement_schedule: Dict) -> str:
        """
        Generate complete DXF file.

        dalot_params:
          {"largeur": 1.5, "hauteur": 1.5, "epaisseur": 0.25,
           "enrobage": 0.04}
        reinforcement_schedule:
          {"zones": [{"zone_id", "position", "description",
                      "bar_diameter_mm", "bar_count", "bar_length_m"}, ...],
           "summary": {...}}
          Legacy reinforcement params
          ({'spacing', 'HA_diameter', 'enrobage'}) are also accepted.
        """
        largeur = float(dalot_params["largeur"])
        hauteur = float(dalot_params["hauteur"])
        epaisseur = float(dalot_params["epaisseur"])

        cfg = self.config
        ox, oy = cfg.origin_x, cfg.origin_y
        sx = ox + largeur + cfg.section_gap

        zones = self._resolve_zones(dalot_params, reinforcement_schedule)
        summary = dict(reinforcement_schedule.get("summary") or {})
        summary.setdefault(
            "total_bars",
            sum(z["bar_count"] for z in zones),
        )

        zones_by_id: Dict[str, Dict] = {}
        for zone in zones:
            key = str(zone["zone_id"]).upper()
            zones_by_id[key] = zone

        doc = self._create_document()
        msp = doc.modelspace()

        self._draw_title_block(msp, ox, oy + hauteur, dalot_params)
        self._draw_plan_view(
            msp, ox, oy, largeur, hauteur, epaisseur,
            zones_by_id.get("SUP", {"bar_count": 1}),
            zones_by_id.get("INF", {"bar_count": 1}),
        )
        self._draw_section_view(
            msp, sx, oy, largeur, hauteur, epaisseur, zones_by_id
        )

        dim_off = 2.0
        self._add_linear_dim(
            msp, (ox, oy), (ox + largeur, oy),
            base=(ox, oy - dim_off), value=largeur, angle=0.0,
        )
        self._add_linear_dim(
            msp, (ox, oy), (ox, oy + hauteur),
            base=(ox - dim_off, oy), value=hauteur, angle=90.0,
        )
        self._add_linear_dim(
            msp, (sx, oy), (sx + largeur, oy),
            base=(sx, oy - dim_off), value=largeur, angle=0.0,
        )
        self._add_linear_dim(
            msp, (sx, oy), (sx, oy + hauteur),
            base=(sx - dim_off, oy), value=hauteur, angle=90.0,
        )
        self._add_linear_dim(
            msp, (sx, oy), (sx + epaisseur, oy),
            base=(sx + largeur / 2.0, oy - dim_off - 1.5),
            value=epaisseur, angle=0.0,
        )

        self._draw_callouts(
            msp, (ox, oy), (sx, oy), largeur, hauteur, zones_by_id
        )
        self._draw_nomenclature_table(
            msp, (sx + largeur + 8.0, oy + hauteur), zones, summary
        )

        doc.saveas(output_path)
        print(f"[DXF] Generated: {output_path}")
        return output_path


# ---------------------------------------------------------------------------
# Excel Nomenclature Generator
# ---------------------------------------------------------------------------

def _weight_per_meter(diameter_mm: float) -> float:
    """Linear steel weight in kg/m (rho = 7850 kg/m3)."""
    rho = 7850
    return rho * math.pi * (diameter_mm / 1000.0) ** 2 / 4.0


class NomenclatureGenerator:
    """Generate Excel nomenclature for reinforcement."""

    HEADERS = ["Repere", "Diametre (mm)", "Longueur (m)", "Nombre",
               "Poids (kg)"]

    def __init__(self):
        self.rebars: List[Dict] = []

    def add_rebar(self, repere: str, diameter: float, length: float,
                  count: int = 1):
        """Add rebar to nomenclature."""
        diameter = float(diameter)
        length = float(length)
        count = int(count or 1)
        unit_weight = _weight_per_meter(diameter) * length
        self.rebars.append({
            "repere": str(repere),
            "diameter": diameter,
            "length": length,
            "count": count,
            "total_weight": round(unit_weight * count, 2),
        })

    def add_rebar_list(self, rebars: List):
        """Add list of RebarInfo objects (or dicts)."""
        for rebar in rebars:
            if isinstance(rebar, dict):
                self.add_rebar(
                    repere=rebar.get("repere", "?"),
                    diameter=rebar.get("diameter", 10),
                    length=rebar.get("length", rebar.get("length_m", 0)),
                    count=int(rebar.get("count", rebar.get("nb", 1)) or 1),
                )
            else:
                self.add_rebar(
                    repere=getattr(rebar, "repere", "?"),
                    diameter=getattr(rebar, "diameter", 10),
                    length=getattr(rebar, "length", 0),
                    count=1,
                )

    def generate_from_params(self, reinforcement: Dict,
                             dalot_params: Dict):
        """
        Generate nomenclature from engineering params.

        Accepts either a reinforcement calculation dict
        ({'sup'/'inf'/'lateral': {'nb', 'length', 'diameter'}})
        or a reinforcement schedule ({'zones': [...]}).
        """
        if not reinforcement:
            return

        if "zones" in reinforcement:
            for zone in reinforcement["zones"]:
                repere = (f"HA{zone.get('bar_diameter_mm', 10)}-"
                          f"{zone.get('zone_id',
                                      zone.get('position', '?'))}")
                self.add_rebar(
                    repere=repere,
                    diameter=zone.get("bar_diameter_mm", 10),
                    length=zone.get("bar_length_m", 0),
                    count=zone.get("bar_count", 1),
                )
            return

        for key, label in (("sup", "SUP"), ("inf", "INF"),
                           ("lateral", "LAT")):
            data = reinforcement.get(key)
            if not data:
                continue
            diameter = data.get("diameter", 10)
            self.add_rebar(
                repere=f"HA{int(diameter)}-{label}",
                diameter=diameter,
                length=data.get("length", 0),
                count=data.get("nb", 1),
            )

    def generate_excel(self, output_path: str,
                       title: str = "Nomenclature Ferraille") -> str:
        """Generate Excel file."""
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = "Nomenclature"

        header_fill = PatternFill(start_color="CCCCCC",
                                  end_color="CCCCCC",
                                  fill_type="solid")
        header_font = Font(bold=True)
        thin = Side(style="thin")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)

        sheet.merge_cells("A1:E1")
        title_cell = sheet.cell(row=1, column=1)
        title_cell.value = title
        title_cell.font = Font(bold=True, size=14)
        title_cell.alignment = Alignment(horizontal="center")

        header_row = 2
        for col, name in enumerate(self.HEADERS, start=1):
            cell = sheet.cell(row=header_row, column=col)
            cell.value = name
            cell.font = header_font
            cell.fill = header_fill
            cell.border = border
            cell.alignment = Alignment(horizontal="center")

        row_idx = header_row + 1
        total_weight = 0.0
        total_count = 0
        for rebar in self.rebars:
            values = [
                rebar["repere"],
                rebar["diameter"],
                round(rebar["length"], 2),
                rebar["count"],
                rebar["total_weight"],
            ]
            for col, value in enumerate(values, start=1):
                cell = sheet.cell(row=row_idx, column=col)
                cell.value = value
                cell.border = border
            total_weight += rebar["total_weight"]
            total_count += rebar["count"]
            row_idx += 1

        totals = ["TOTAL", "", "", total_count, round(total_weight, 2)]
        for col, value in enumerate(totals, start=1):
            cell = sheet.cell(row=row_idx, column=col)
            cell.value = value
            cell.font = header_font
            cell.border = border

        widths = [14, 14, 12, 10, 12]
        from openpyxl.utils import get_column_letter
        for col, width in enumerate(widths, start=1):
            sheet.column_dimensions[get_column_letter(col)].width = width

        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(str(path))
        print(f"[EXCEL] Generated: {path}")
        return str(path)
