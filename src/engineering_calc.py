"""
engineering_calc.py - Deterministic BAEL91 Validation
NO LLM math - pure deterministic calculations
"""
import math
from typing import Dict, Tuple
from dataclasses import dataclass


@dataclass
class RebarInfo:
    """Information about a single rebar"""
    repere: str
    diameter: float  # mm
    length: float    # m
    position: str    # SUP or INF
    spacing: float   # m
    weight_per_m: float  # kg/m
    total_weight: float  # kg


class BAEL91:
    """BAEL91 - Règle BAEL 91 révisée 99"""
    
    @staticmethod
    def concrete_class(fc28: float) -> str:
        """Determine concrete class from fc28"""
        classes = {25: "C25/30", 28: "C28/35", 30: "C30/37", 35: "C35/45"}
        return classes.get(int(fc28), f"C{int(fc28)}")
    
    @staticmethod
    def steel_class(fe: float) -> str:
        """Map yield strength (MPa) to the French grade designation used
        in the historical documents (NF A 35-015: FeE215/235/400/500).

        Example from NC OH1.1: 'Acier Haute Adhérence Fe E50 f e = 500 Mpa'.
        """
        grades = [
            (500, "Fe E 500"),
            (400, "Fe E 400"),
            (250, "Fe E 250"),
            (235, "Fe E 235"),
            (215, "Fe E 215"),
        ]
        for threshold, name in grades:
            if fe >= threshold:
                return name
        return "Unknown"
    
    @staticmethod
    def design_concrete(fc28: float) -> float:
        """fcd = alpha * fc28 / gammac"""
        alpha = 1.0
        gammac = 1.5
        return alpha * fc28 / gammac
    
    @staticmethod
    def design_steel(fe: float) -> float:
        """fyd = fe / gammas"""
        gammas = 1.15
        return fe / gammas
    
    @staticmethod
    def min_reinforcement_ratio(fc28: float, fe: float) -> float:
        """BAEL91 - smin = max(0.002, 0.25*fctd/fyd)"""
        fctd = 0.6 * math.sqrt(fc28) / 1.5  # approximate
        fyd = BAEL91.design_steel(fe)
        smin = max(0.002, 0.25 * fctd / fyd)
        return smin
    
    @staticmethod
    def rebar_area(diameter: float) -> float:
        """Area of a rebar in cm2"""
        return math.pi * (diameter / 10) ** 2 / 4
    
    @staticmethod
    def weight_per_meter(diameter: float) -> float:
        """Weight per meter in kg/m"""
        rho = 7850  # kg/m3
        return rho * math.pi * (diameter / 1000) ** 2 / 4


class StructuralCalc:
    """Structural calculations for dalot"""
    
    def __init__(self, fc28: float = 28.0, fe: float = 500.0, enrobage: float = 4.0):
        self.fc28 = fc28
        self.fe = fe
        self.enrobage = enrobage
        self.bael = BAEL91()
    
    def calculate_dalot_reinforcement(self, 
                                       largeur: float = 1.50,
                                       hauteur: float = 1.50,
                                       epaisseur: float = 0.30,
                                       spacing: float = 0.20,
                                       diameter: int = 10) -> Dict:
        """Calculate reinforcement for dalot"""
        
        perimeter = 2 * (largeur + hauteur)
        perimeter_sup = largeur + 2 * epaisseur
        perimeter_inf = largeur + 2 * epaisseur
        perimeter_lateral = hauteur
        
        spacing_eff = spacing
        
        nb_sup = math.ceil(perimeter_sup / spacing_eff) + 1
        nb_inf = math.ceil(perimeter_inf / spacing_eff) + 1
        nb_lat = math.ceil(perimeter_lateral / spacing_eff) + 1
        
        length_sup = largeur + 2 * self.enrobage / 100
        length_inf = largeur + 2 * self.enrobage / 100
        length_lat = hauteur
        
        area_bar = self.bael.rebar_area(diameter)
        weight_bar = self.bael.weight_per_meter(diameter)
        
        rebar_area_sup = nb_sup * area_bar / (largeur * 100)
        rebar_area_min = self.bael.min_reinforcement_ratio(self.fc28, self.fe) * epaisseur * 100 * 100
        
        return {
            "sup": {
                "nb": nb_sup,
                "length": length_sup,
                "diameter": diameter,
                "area": area_bar,
                "weight": weight_bar * length_sup
            },
            "inf": {
                "nb": nb_inf,
                "length": length_inf,
                "diameter": diameter,
                "area": area_bar,
                "weight": weight_bar * length_inf
            },
            "lateral": {
                "nb": nb_lat,
                "length": length_lat,
                "diameter": diameter,
                "area": area_bar,
                "weight": weight_bar * length_lat
            },
            "total_area": nb_sup * area_bar + nb_inf * area_bar + nb_lat * area_bar,
            "total_weight": (nb_sup + nb_inf + nb_lat) * weight_bar * length_sup,
            "as_min_required": rebar_area_min
        }
    
    def verify_shear(self, tau_max: float, tau_lim: float, Qmax: float) -> Dict:
        """BAEL91 shear verification"""
        utilisation = tau_max / tau_lim * 100
        
        return {
            "tau_max": tau_max,
            "tau_lim": tau_lim,
            "utilisation_pct": utilisation,
            "is_ok": tau_max <= tau_lim,
            "Qmax": Qmax
        }
    
    def generate_rebar_list(self, reinforcement: Dict, spacing: float = 0.20) -> list:
        """Generate complete rebar list with repere.

        spacing must come from NC extraction; the default here is only a
        fallback for callers that don't provide one.
        """
        rebars = []
        repere_num = 1

        for pos_type in ["sup", "inf", "lateral"]:
            data = reinforcement[pos_type]
            for i in range(data["nb"]):
                rebar = RebarInfo(
                    repere=f"HA{data['diameter']}-{repere_num:03d}",
                    diameter=data["diameter"],
                    length=data["length"],
                    position=pos_type.upper(),
                    spacing=spacing,
                    weight_per_m=self.bael.weight_per_meter(data["diameter"]),
                    total_weight=self.bael.weight_per_meter(data["diameter"]) * data["length"]
                )
                rebars.append(rebar)
                repere_num += 1

        return rebars


class FerraillageValidator:
    """Validate ferraillage against BAEL91"""
    
    def __init__(self):
        self.bael = BAEL91()
    
    def validate(self, rebars: list, concrete_fc28: float, steel_fe: float) -> Dict:
        """Validate a set of rebars"""
        total_area = sum(self.bael.rebar_area(r.diameter) for r in rebars)
        total_weight = sum(r.total_weight for r in rebars)
        
        as_min = self.bael.min_reinforcement_ratio(concrete_fc28, steel_fe) * 10000
        
        return {
            "total_area_cm2": total_area,
            "total_weight_kg": total_weight,
            "as_min_required": as_min,
            "is_ok": total_area >= as_min,
            "rebars": len(rebars)
        }
