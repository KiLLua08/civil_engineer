"""
agent.py - Civil Agent Orchestrator
Coordinates loader, parser, calculator, and generators
"""
from typing import Dict, List, Optional
from pathlib import Path
from datetime import datetime

from .loader import PDFLoader, PDFDocument
from .chunker import DocumentChunker, Chunk
from .embedder import BatchEmbedder
from .vector_store import VectorStore
from .nc_parser import NCParser, NCData
from .engineering_calc import StructuralCalc, FerraillageValidator, BAEL91
from .ferraillage_generator import (
    DalotDXFGenerator, NomenclatureGenerator, DrawingConfig
)


class CivilAgent:
    """Main agent orchestrating the MVP pipeline"""
    
    def __init__(self, data_dir: str = "./data", output_dir: str = "./output"):
        self.data_dir = data_dir
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        self.loader = PDFLoader(data_dir)
        self.chunker = DocumentChunker()
        self.embedder = BatchEmbedder(batch_size=32)
        self.vector_store = VectorStore()
        self.nc_parser = NCParser()
        self.validator = FerraillageValidator()
        self.dxf_generator = DalotDXFGenerator()
        self.nomenclature_generator = NomenclatureGenerator()
    
    def run(self) -> Dict:
        """Execute the complete MVP pipeline"""
        print("=" * 60)
        print("CIVIL AGENT - MVP PIPELINE")
        print(f"Started: {datetime.now()}")
        print("=" * 60)
        
        results = {
            "documents_loaded": 0,
            "chunks_created": 0,
            "nc_documents": 0,
            "dxf_generated": None,
            "excel_generated": None,
            "validation": None
        }
        
        # Task 1: Load and process documents
        print("\n[TASK 1] Loading 52 PDFs...")
        documents = self.loader.load_all_pdfs()
        results["documents_loaded"] = len(documents)
        
        if not documents:
            print("[TASK 1] No documents found. Creating sample data...")
            documents = self._create_sample_documents()
        
        # Chunk documents
        print("\n[TASK 1] Chunking documents...")
        chunks = self.chunker.chunk_documents(
            [self._doc_to_dict(d) for d in documents]
        )
        results["chunks_created"] = len(chunks)
        
        # Embed and store
        print("\n[TASK 1] Embedding chunks...")
        embeddings = self.embedder.embed_chunks(chunks)
        self.vector_store.add_embeddings(embeddings)
        
        # Task 2: Parse NC documents
        print("\n[TASK 2] Parsing NC documents...")
        nc_data_list = self.nc_parser.parse_all_nc(
            [self._doc_to_dict(d) for d in documents]
        )
        results["nc_documents"] = len(nc_data_list)
        
        # Use parsed data or defaults - merge with fallbacks
        if nc_data_list:
            nc_data = nc_data_list[0]
            reinforcement = self.nc_parser.get_ferraillage_data(nc_data)
            print(f"[TASK 2] First NC doc: {nc_data.reference}")
            print(f"[TASK 2] Parsed: fc28={reinforcement['fc28']}, fe={reinforcement['fe']}, spacing={reinforcement['spacing']}, HA={reinforcement['HA_diameter']}")
        else:
            reinforcement = self._get_default_reinforcement()
        
        # Ensure no zero values for critical fields (scanner OCR may fail)
        defaults = self._get_default_reinforcement()
        for key in ["fc28", "fe", "enrobage", "As_min", "HA_diameter", "spacing"]:
            if reinforcement.get(key, 0) == 0:
                reinforcement[key] = defaults[key]
                print(f"[TASK 2] Fallback {key} = {defaults[key]}")
        
        dalot = reinforcement.get("dalot", {})
        for key in ["largeur", "hauteur", "epaisseur"]:
            if dalot.get(key, 0) == 0:
                dalot[key] = defaults["dalot"][key]
                print(f"[TASK 2] Fallback dalot.{key} = {defaults['dalot'][key]}")
        reinforcement["dalot"] = dalot
        
        # Task 3: Generate DXF and Excel
        print("\n[TASK 3] Generating DXF and Excel...")
        dxf_path = self._generate_dxf(reinforcement)
        results["dxf_generated"] = str(dxf_path)
        
        excel_path = self._generate_excel(reinforcement)
        results["excel_generated"] = str(excel_path)
        
        # Validation
        print("\n[VALIDATION] Running BAEL91 validation...")
        validation = self._validate(reinforcement)
        results["validation"] = validation
        
        print("\n" + "=" * 60)
        print("MVP COMPLETE")
        print(f"DXF: {results['dxf_generated']}")
        print(f"Excel: {results['excel_generated']}")
        print("=" * 60)
        
        return results
    
    def _doc_to_dict(self, doc) -> Dict:
        """Convert PDFDocument to dict"""
        if isinstance(doc, dict):
            return doc
        return {
            "path": doc.path,
            "filename": doc.filename,
            "doc_type": doc.doc_type.value,
            "reference": doc.reference,
            "pages": doc.pages,
            "metadata": doc.metadata,
            "is_scanned": doc.is_scanned
        }
    
    def _create_sample_documents(self) -> List[PDFDocument]:
        """Create sample documents for testing"""
        from .loader import PDFDocument, PDFType
        
        sample_pages = [
            {"page_num": 1, "text": "Note de Calcul\nDalot 1.50x1.50", "words": [], "width": 595, "height": 842, "is_scanned": False},
            {"page_num": 2, "text": "fc28=25 MPa\nfe=500 MPa\nenrobage=4cm", "words": [], "width": 595, "height": 842, "is_scanned": False},
            {"page_num": 8, "text": "As,min=2.46 cm2/m\nHA10 e=20\nHA8 e=20\ntau_max=1.01 MPa\ntau_lim=1.17 MPa\nQmax=25.81 kN", "words": [], "width": 595, "height": 842, "is_scanned": False},
        ]
        
        doc = PDFDocument(
            path="./data/sample.pdf",
            filename="EXE-GC-NC-0001-A.pdf",
            doc_type=PDFType.TEXT_NC,
            reference="EXE-GC-NC-0001",
            pages=sample_pages,
            metadata={"doc_type": "text_nc", "is_scanned": False},
            is_scanned=False
        )
        
        return [doc]
    
    def _get_default_reinforcement(self) -> Dict:
        """Default reinforcement params from real NC data"""
        return {
            "reference": "EXE-GC-NC-0001",
            "fc28": 28.0,
            "fe": 500.0,
            "enrobage": 4.0,
            "As_min": 2.46,
            "HA_diameter": 10,
            "spacing": 0.20,
            "dalot": {
                "largeur": 1.50,
                "hauteur": 1.50,
                "epaisseur": 0.30
            }
        }
    
    def _generate_dxf(self, reinforcement: Dict) -> Path:
        """Generate DXF file"""
        dalot_params = reinforcement.get("dalot", {})
        output_path = self.output_dir / "ferraillage.dxf"
        
        self.dxf_generator.generate_dxf(
            str(output_path),
            dalot_params,
            reinforcement
        )
        
        return output_path
    
    def _generate_excel(self, reinforcement: Dict) -> Path:
        """Generate Excel nomenclature"""
        dalot_params = reinforcement.get("dalot", {})
        output_path = self.output_dir / "nomenclature.xlsx"
        
        self.nomenclature_generator.generate_from_params(reinforcement, dalot_params)
        self.nomenclature_generator.generate_excel(
            str(output_path),
            f"Nomenclature Ferraille - {reinforcement.get('reference', 'DALOT')}"
        )
        
        return output_path
    
    def _validate(self, reinforcement: Dict) -> Dict:
        """Validate against BAEL91"""
        dalot_params = reinforcement.get("dalot", {})
        calc = StructuralCalc(
            reinforcement.get("fc28", 28),
            reinforcement.get("fe", 500),
            reinforcement.get("enrobage", 4)
        )
        
        reinf = calc.calculate_dalot_reinforcement(
            dalot_params.get("largeur", 1.50),
            dalot_params.get("hauteur", 1.50),
            dalot_params.get("epaisseur", 0.30),
            reinforcement.get("spacing", 0.20),
            reinforcement.get("HA_diameter", 10)
        )
        
        rebars = calc.generate_rebar_list(reinf)
        
        validation = self.validator.validate(
            rebars,
            reinforcement.get("fc28", 28),
            reinforcement.get("fe", 500)
        )
        
        print(f"[VALID] Total area: {validation['total_area_cm2']:.2f} cm2")
        print(f"[VALID] Min required: {validation['as_min_required']:.2f} cm2")
        print(f"[VALID] Status: {'OK' if validation['is_ok'] else 'NOT OK'}")
        
        return validation
