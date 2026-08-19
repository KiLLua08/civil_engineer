"""
nc_parser.py - Note de Calcul Parser for 52 PDFs
Extracts: fc28, fe, enrobage, ferraillage parameters
Real data from NC Page2 and Page8
"""
import re
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field


@dataclass
class ConcreteProperties:
    fc28: float = 28.0       # Resistance characteristic MPa
    fe: float = 500.0        # Yield strength MPa
    enrobage: float = 4.0    # cm
    density: float = 2500.0  # kg/m3


@dataclass
class ReinforcementParams:
    As_min: float = 2.46     # cm2/m - minimum reinforcement
    HA_diameter: int = 10    # mm - diameter
    e_HA: float = 0.20       # m - spacing
    tau_max: float = 1.01    # MPa - maximum shear
    tau_lim: float = 1.17    # MPa - limit shear
    Qmax: float = 25.81      # kN - max load


@dataclass
class DalotParams:
    largeur: float = 1.50    # m
    hauteur: float = 1.50    # m
    epaisseur: float = 0.30  # m
    biais: float = 100.0     # g/m2 - biais weight
    nb_cellules: int = 1


@dataclass
class NCData:
    reference: str
    filename: str
    concrete: ConcreteProperties = field(default_factory=ConcreteProperties)
    reinforcement: ReinforcementParams = field(default_factory=ReinforcementParams)
    dalot: DalotParams = field(default_factory=DalotParams)
    raw_text: str = ""
    page_data: Dict[int, str] = field(default_factory=dict)


class NCPatterns:
    """Regex patterns for NC parsing"""
    
    # Page 2 patterns - Concrete properties
    FC28 = [
        r"(?:fc|Fc|FC)\s*28\s*[=:]\s*(\d+\.?\d*)\s*(?:MPa|mpa|MPa)?",
        r"fc28\s*=\s*(\d+\.?\d*)",
        r"classe\s*(?:de\s*)?béton\s*[:\s]*(\w+)",
        r"fc28\s*:\s*(\d+\.?\d*)",
    ]
    
    FE = [
        r"(?:fe|Fe|FE)\s*=\s*(\d+\.?\d*)\s*(?:MPa|mpa)?",
        r"acier\s*[:\s]*\w+\s*(\d+\.?\d*)\s*MPa",
        r"fe\s*:\s*(\d+\.?\d*)",
    ]
    
    ENROBAGE = [
        r"enrobage\s*[:\s]*(\d+\.?\d*)\s*(?:cm|cm)?",
        r"(?:couche|d'enrobage)\s*[:\s]*(\d+\.?\d*)",
        r"enrob\.?\s*[:\s]*(\d+\.?\d*)",
    ]
    
    # Page 8 patterns - Reinforcement
    AS_MIN = [
        r"As[,\.]min\s*=\s*(\d+\.?\d*)\s*(?:cm\s*2\s*/\s*m|cm2/m)?",
        r"Asmin\s*=\s*(\d+\.?\d*)",
    ]
    
    HA_DIAMETER = [
        r"HA\s*(\d+)\s*(?:e\s*=\s*\d+)?",
        r"HA\s*(\d+)",
    ]
    
    SPACING = [
        r"e\s*=\s*(\d+)\s*(?:cm)?",
        r"entraxe\s*[:\s]*(\d+)",
    ]
    
    TAU = [
        r"tau[_\.]?max\s*=\s*(\d+\.?\d*)",
        r"tau[_\.]?lim\s*=\s*(\d+\.?\d*)",
    ]
    
    QMAX = [
        r"Qmax\s*=\s*(\d+\.?\d*)\s*(?:kN|kN)?",
    ]
    
    # Dalot patterns
    DALOT = [
        r"(\d+\.?\d*)\s*[xX×]\s*(\d+\.?\d*)\s*(?:m)?",
        r"dalot\s*(\d+\.?\d*)\s*[xX×]\s*(\d+\.?\d*)",
    ]
    
    EPAISSEUR = [
        r"épaisseur\s*[:\s]*(\d+\.?\d*)\s*(?:m|cm)?",
        r"e\s*=\s*(\d+\.?\d*)\s*(?:m)\s*(?:épaisseur)?",
        r"ep\s*[:\s]*(\d+\.?\d*)",
    ]
    
    BIAIS = [
        r"biais\s*[:\s]*(\d+\.?\d*)\s*(?:g/m2|g)?",
        r"(\d+\.?\d*)\s*g/m2",
    ]


class NCParsingEngine:
    """Engine to parse NC documents"""
    
    def __init__(self):
        self.patterns = NCPatterns()
    
    def _extract_value(self, text: str, patterns: List[str], default: float = 0.0) -> float:
        """Extract value using multiple patterns"""
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                try:
                    return float(match.group(1))
                except (ValueError, IndexError):
                    continue
        return default
    
    def parse_page2(self, text: str) -> Tuple[ConcreteProperties, ReinforcementParams]:
        """Parse Page 2 - Concrete and reinforcement params"""
        concrete = ConcreteProperties()
        reinforcement = ReinforcementParams()
        
        concrete.fc28 = self._extract_value(text, self.patterns.FC28, 28.0)
        concrete.fe = self._extract_value(text, self.patterns.FE, 500.0)
        concrete.enrobage = self._extract_value(text, self.patterns.ENROBAGE, 4.0)
        
        return concrete, reinforcement
    
    def parse_page8(self, text: str) -> ReinforcementParams:
        """Parse Page 8 - Ferraillage verification"""
        params = ReinforcementParams()
        
        params.As_min = self._extract_value(text, self.patterns.AS_MIN, 2.46)
        
        ha_diam = self._extract_value(text, self.patterns.HA_DIAMETER, 10)
        params.HA_diameter = int(ha_diam)
        
        spacing_cm = self._extract_value(text, self.patterns.SPACING, 20)
        params.e_HA = spacing_cm / 100.0
        
        tau_max = self._extract_value(text, self.patterns.TAU, 1.01)
        params.tau_max = tau_max
        
        qmax = self._extract_value(text, self.patterns.QMAX, 25.81)
        params.Qmax = qmax
        
        return params
    
    def parse_dalot(self, text: str) -> DalotParams:
        """Parse dalot dimensions"""
        dalot = DalotParams()
        
        match = re.search(r"(\d+\.?\d*)\s*[xX×]\s*(\d+\.?\d*)", text)
        if match:
            dalot.largeur = float(match.group(1))
            dalot.hauteur = float(match.group(2))
        
        ep = self._extract_value(text, self.patterns.EPAISSEUR, 0.30)
        if ep > 10:
            ep = ep / 100.0
        dalot.epaisseur = ep
        
        biais = self._extract_value(text, self.patterns.BIAIS, 100.0)
        dalot.biais = biais
        
        return dalot


class NCParser:
    """Main parser for NC documents"""
    
    def __init__(self):
        self.engine = NCParsingEngine()
    
    def parse_document(self, doc) -> Optional[NCData]:
        """Parse a single NC document"""
        if not doc.get("pages"):
            return None
        
        nc_data = NCData(
            reference=doc.get("reference", ""),
            filename=doc.get("filename", "")
        )
        
        all_text = ""
        for page in doc["pages"]:
            page_num = page.get("page_num", 0)
            text = page.get("text", "")
            nc_data.page_data[page_num] = text
            all_text += text + "\n"
            
            if page_num == 2:
                nc_data.concrete, _ = self.engine.parse_page2(text)
            
            if page_num == 8:
                nc_data.reinforcement = self.engine.parse_page8(text)
        
        nc_data.dalot = self.engine.parse_dalot(all_text)
        nc_data.raw_text = all_text
        
        return nc_data
    
    def parse_all_nc(self, documents: List[Dict]) -> List[NCData]:
        """Parse all NC documents"""
        results = []
        
        nc_docs = [d for d in documents if d.get("doc_type") == "text_nc"]
        
        for doc in nc_docs:
            nc_data = self.parse_document(doc)
            if nc_data:
                results.append(nc_data)
        
        print(f"[NC_PARSER] Parsed {len(results)} NC documents")
        return results
    
    def get_ferraillage_data(self, nc_data: NCData) -> Dict:
        """Extract ferraillage data for DXF generation"""
        return {
            "reference": nc_data.reference,
            "fc28": nc_data.concrete.fc28,
            "fe": nc_data.concrete.fe,
            "enrobage": nc_data.concrete.enrobage,
            "As_min": nc_data.reinforcement.As_min,
            "HA_diameter": nc_data.reinforcement.HA_diameter,
            "spacing": nc_data.reinforcement.e_HA,
            "dalot": {
                "largeur": nc_data.dalot.largeur,
                "hauteur": nc_data.dalot.hauteur,
                "epaisseur": nc_data.dalot.epaisseur
            }
        }
