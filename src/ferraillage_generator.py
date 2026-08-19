"""
ferraillage_generator.py - DXF + Excel Generator
Generates: ferraillage.dxf (Armacad style) + nomenclature.xlsx TODAY
"""
import math
from typing import Dict, List, Tuple
from pathlib import Path
from dataclasses import dataclass

import ezdxf
from ezdxf import units
from ezdxf.math import Vec2
import openpyxl
from openpyxl.styles import Font, Alignment, Border, Side


@dataclass
class DrawingConfig:
    """Configuration for DXF drawing"""
    scale: float = 1.0
    title_block_height: float = 50.0
    margin: float = 20.0
    font_height: float = 2.5
    dimension_height: float = 2.0
    arrow_size: float = 1.0


class DXFLayers:
    """Standard layers for civil engineering DXF"""
    
    LAYERS = {
        "COFFRAGE": {"color": 8, "linetype": "Continuous"},
        "FERRAILLAGE_SUP": {"color": 1, "linetype": "Continuous"},
        "FERRAILLAGE_INF": {"color": 3, "linetype": "Continuous"},
        "REPERES": {"color": 7, "linetype": "Continuous"},
        "COTATION": {"color": 5, "linetype": "Continuous"},
        "TEXTE": {"color": 7, "linetype": "Continuous"},
        "CONTOUR": {"color": 7, "linetype": "Continuous"},
        "AXIS": {"color": 2, "linetype": "CENTER"},
    }
    
    @staticmethod
    def create_layers(doc):
        """Create all layers in DXF document"""
        for name, props in DXFLayers.LAYERS.items():
            doc.layers.add(name, color=props["color"])


class CoffrageDrawer:
    """Draw formwork (coffrage) in DXF"""
    
    def __init__(self, config: DrawingConfig):
        self.config = config
    
    def draw_dalot_coffrage(self, msp, 
                             origin_x: float, origin_y: float,
                             largeur: float, hauteur: float, epaisseur: float):
        """Draw dalot formwork plan view"""
        layer = "COFFRAGE"
        
        x1, y1 = origin_x, origin_y
        x2, y2 = origin_x + largeur, origin_y + hauteur
        
        msp.add_lwpolyline(
            [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)],
            dxfattribs={"layer": layer}
        )
        
        inner_x1 = x1 + epaisseur
        inner_y1 = y1 + epaisseur
        inner_x2 = x2 - epaisseur
        inner_y2 = y2 - epaisseur
        
        msp.add_lwpolyline(
            [(inner_x1, inner_y1), (inner_x2, inner_y1), 
             (inner_x2, inner_y2), (inner_x1, inner_y2), (inner_x1, inner_y1)],
            dxfattribs={"layer": layer}
        )
        
        msp.add_line(
            (x1, y1 + hauteur/2),
            (x2, y1 + hauteur/2),
            dxfattribs={"layer": "AXIS"}
        )
        msp.add_line(
            (x1 + largeur/2, y1),
            (x1 + largeur/2, y2),
            dxfattribs={"layer": "AXIS"}
        )
    
    def draw_dalot_coupe(self, msp,
                          origin_x: float, origin_y: float,
                          largeur: float, hauteur: float, epaisseur: float):
        """Draw dalot cross-section"""
        layer = "COFFRAGE"
        
        x1, y1 = origin_x, origin_y
        x2, y2 = origin_x + largeur, origin_y + hauteur
        
        msp.add_lwpolyline(
            [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)],
            dxfattribs={"layer": layer}
        )


class FerraillageDrawer:
    """Draw reinforcement (ferraillage) in DXF"""
    
    def __init__(self, config: DrawingConfig):
        self.config = config
    
    def draw_rebar_plan(self, msp, 
                        origin_x: float, origin_y: float,
                        largeur: float, hauteur: float,
                        spacing: float, diameter: int, layer: str = "FERRAILLAGE_SUP"):
        """Draw rebars in plan view"""
        x_start = origin_x
        y_end = origin_y + hauteur
        
        num_bars = int(hauteur / spacing) + 1
        
        for i in range(num_bars):
            y = origin_y + i * spacing
            if y <= y_end:
                msp.add_line(
                    (origin_x, y),
                    (origin_x + largeur, y),
                    dxfattribs={
                        "layer": layer,
                        "lineweight": 50
                    }
                )
    
    def draw_rebar_coupe(self, msp,
                          origin_x: float, origin_y: float,
                          largeur: float, hauteur: float,
                          spacing: float, diameter: int, layer: str = "FERRAILLAGE_SUP"):
        """Draw rebars in cross-section (as dots)"""
        num_bars = int(largeur / spacing) + 1
        radius = diameter / 200.0
        
        for i in range(num_bars):
            x = origin_x + i * spacing
            if x <= origin_x + largeur:
                center = (x, origin_y + hauteur / 2)
                msp.add_circle(
                    center=center,
                    radius=radius,
                    dxfattribs={"layer": layer}
                )
    
    def draw_rebar_with_repere(self, msp,
                                x: float, y: float,
                                length: float, offset: float,
                                repere: str, diameter: int):
        """Draw rebar with repere label"""
        msp.add_line(
            (x, y + offset),
            (x + length, y + offset),
            dxfattribs={
                "layer": "FERRAILLAGE_SUP",
                "lineweight": 70
            }
        )
        
        msp.add_text(
            repere,
            dxfattribs={
                "layer": "REPERES",
                "height": self.config.font_height,
                "insert": (x + length / 2, y + offset + 1.5)
            }
        )


class CotationDrawer:
    """Draw dimensions (cotes) in DXF"""
    
    def __init__(self, config: DrawingConfig):
        self.config = config
    
    def add_linear_dim(self, msp, 
                       p1: Tuple, p2: Tuple, 
                       distance: float, text: str = ""):
        """Add linear dimension"""
        dim_line = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        
        msp.add_line(p1, p2, dxfattribs={"layer": "COTATION"})
        
        if not text:
            length = math.sqrt((p2[0] - p1[0])**2 + (p2[1] - p1[1])**2)
            text = f"{length:.2f}"
        
        msp.add_text(
            text,
            dxfattribs={
                "layer": "COTATION",
                "height": self.config.dimension_height,
                "insert": (dim_line[0], dim_line[1] + distance)
            }
        )


class DalotDXFGenerator:
    """Main DXF generator for dalot ferraillage"""
    
    def __init__(self, config: DrawingConfig = None):
        self.config = config or DrawingConfig()
        self.coffrage_drawer = CoffrageDrawer(self.config)
        self.ferraillage_drawer = FerraillageDrawer(self.config)
        self.cotation_drawer = CotationDrawer(self.config)
    
    def generate_dxf(self, 
                     output_path: str,
                     dalot_params: Dict,
                     reinforcement: Dict,
                     rebars: list = None) -> str:
        """Generate complete DXF file"""
        doc = ezdxf.new("R2010")
        doc.units = units.M
        msp = doc.modelspace()
        
        DXFLayers.create_layers(doc)
        
        largeur = dalot_params.get("largeur", 1.50)
        hauteur = dalot_params.get("hauteur", 1.50)
        epaisseur = dalot_params.get("epaisseur", 0.30)
        
        origin_x = 50
        origin_y = 50
        
        self.coffrage_drawer.draw_dalot_coffrage(
            msp, origin_x, origin_y, largeur, hauteur, epaisseur
        )
        
        spacing = reinforcement.get("spacing", 0.20) or 0.20
        diameter = reinforcement.get("HA_diameter", 10) or 10
        
        self.ferraillage_drawer.draw_rebar_plan(
            msp, origin_x, origin_y, largeur, hauteur,
            spacing, diameter, "FERRAILLAGE_SUP"
        )
        
        self.ferraillage_drawer.draw_rebar_plan(
            msp, origin_x, origin_y, largeur, hauteur,
            spacing, diameter, "FERRAILLAGE_INF"
        )
        
        self.cotation_drawer.add_linear_dim(
            msp,
            (origin_x, origin_y - 10),
            (origin_x + largeur, origin_y - 10),
            -5,
            f"{largeur:.2f} m"
        )
        
        self.cotation_drawer.add_linear_dim(
            msp,
            (origin_x - 10, origin_y),
            (origin_x - 10, origin_y + hauteur),
            -5,
            f"{hauteur:.2f} m"
        )
        
        coupe_x = origin_x + largeur + 30
        self.coffrage_drawer.draw_dalot_coupe(
            msp, coupe_x, origin_y, largeur, hauteur, epaisseur
        )
        
        self.ferraillage_drawer.draw_rebar_coupe(
            msp, coupe_x, origin_y, largeur, hauteur,
            spacing, diameter, "FERRAILLAGE_SUP"
        )
        
        title_x = origin_x
        title_y = origin_y + hauteur + 20
        
        msp.add_text(
            "PLAN DE FERRAILLAGE - DALOT",
            dxfattribs={
                "layer": "TEXTE",
                "height": 5.0,
                "insert": (title_x, title_y)
            }
        )
        
        msp.add_text(
            f"{largeur:.2f} x {hauteur:.2f} m - e = {epaisseur:.2f} m",
            dxfattribs={
                "layer": "TEXTE",
                "height": 3.0,
                "insert": (title_x, title_y - 10)
            }
        )
        
        msp.add_text(
            f"HA{diameter} e={spacing*100:.0f} cm",
            dxfattribs={
                "layer": "TEXTE",
                "height": 3.0,
                "insert": (title_x, title_y - 20)
            }
        )
        
        doc.saveas(output_path)
        print(f"[DXF] Generated: {output_path}")
        return output_path


class NomenclatureGenerator:
    """Generate Excel nomenclature for reinforcement"""
    
    HEADERS = ["Repere", "Diametre (mm)", "Longueur (m)", "Nombre", "Poids (kg)"]
    
    def __init__(self):
        self.rebar_data = []
    
    def add_rebar(self, repere: str, diameter: float, length: float, count: int = 1):
        """Add rebar to nomenclature"""
        weight_per_m = 7850 * math.pi * (diameter / 1000) ** 2 / 4
        total_weight = weight_per_m * length * count
        
        self.rebar_data.append({
            "repere": repere,
            "diameter": diameter,
            "length": length,
            "count": count,
            "weight_per_m": weight_per_m,
            "total_weight": total_weight
        })
    
    def add_rebar_list(self, rebars: list):
        """Add list of RebarInfo objects"""
        for rebar in rebars:
            self.add_rebar(
                rebar.repere,
                rebar.diameter,
                rebar.length,
                1
            )
    
    def generate_from_params(self, reinforcement: Dict, dalot_params: Dict):
        """Generate nomenclature from engineering params"""
        largeur = dalot_params.get("largeur", 1.50) or 1.50
        hauteur = dalot_params.get("hauteur", 1.50) or 1.50
        epaisseur = dalot_params.get("epaisseur", 0.30) or 0.30
        spacing = reinforcement.get("spacing", 0.20) or 0.20
        diameter = reinforcement.get("HA_diameter", 10) or 10
        
        enrobage = reinforcement.get("enrobage", 0.04) or 0.04
        
        num_sup = int(largeur / spacing) + 1
        num_inf = int(largeur / spacing) + 1
        num_lat = int(hauteur / spacing) + 1
        
        length_bar = largeur + 2 * enrobage
        
        repere_num = 1
        
        for i in range(num_sup):
            self.add_rebar(
                f"HA{diameter}-{repere_num:03d}",
                diameter,
                length_bar,
                1
            )
            repere_num += 1
        
        for i in range(num_inf):
            self.add_rebar(
                f"HA{diameter}-{repere_num:03d}",
                diameter,
                length_bar,
                1
            )
            repere_num += 1
        
        for i in range(num_lat):
            self.add_rebar(
                f"HA{diameter}-{repere_num:03d}",
                diameter,
                hauteur,
                1
            )
            repere_num += 1
    
    def generate_excel(self, output_path: str, title: str = "Nomenclature Ferraille") -> str:
        """Generate Excel file"""
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Nomenclature"
        
        header_font = Font(bold=True, size=12)
        header_fill = openpyxl.styles.PatternFill(start_color="CCCCCC", end_color="CCCCCC", fill_type="solid")
        thin_border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )
        
        ws.merge_cells('A1:E1')
        ws['A1'] = title
        ws['A1'].font = Font(bold=True, size=14)
        ws['A1'].alignment = Alignment(horizontal='center')
        
        for col, header in enumerate(self.HEADERS, 1):
            cell = ws.cell(row=3, column=col, value=header)
            cell.font = header_font
            cell.fill = header_fill
            cell.border = thin_border
            cell.alignment = Alignment(horizontal='center')
        
        for row, rebar in enumerate(self.rebar_data, 4):
            ws.cell(row=row, column=1, value=rebar["repere"]).border = thin_border
            ws.cell(row=row, column=2, value=rebar["diameter"]).border = thin_border
            ws.cell(row=row, column=3, value=round(rebar["length"], 2)).border = thin_border
            ws.cell(row=row, column=4, value=rebar["count"]).border = thin_border
            ws.cell(row=row, column=5, value=round(rebar["total_weight"], 2)).border = thin_border
        
        total_row = len(self.rebar_data) + 4
        ws.cell(row=total_row, column=1, value="TOTAL").font = Font(bold=True)
        ws.cell(row=total_row, column=4, value=sum(r["count"] for r in self.rebar_data))
        ws.cell(row=total_row, column=5, value=round(sum(r["total_weight"] for r in self.rebar_data), 2))
        
        ws.column_dimensions['A'].width = 15
        ws.column_dimensions['B'].width = 15
        ws.column_dimensions['C'].width = 15
        ws.column_dimensions['D'].width = 10
        ws.column_dimensions['E'].width = 15
        
        wb.save(output_path)
        print(f"[EXCEL] Generated: {output_path}")
        return output_path
