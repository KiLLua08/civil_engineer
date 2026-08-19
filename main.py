"""
main.py - MVP Entry Point for Civil Agent
python main.py -> generates ferraillage.dxf + nomenclature.xlsx
"""
import sys
from pathlib import Path

from src.agent import CivilAgent


def main():
    """Main entry point"""
    print("Civil Agent MVP - 52 PDFs Processing")
    print("=" * 60)
    
    data_dir = "./data"
    output_dir = "./output"
    
    if len(sys.argv) > 1:
        data_dir = sys.argv[1]
    if len(sys.argv) > 2:
        output_dir = sys.argv[2]
    
    agent = CivilAgent(data_dir=data_dir, output_dir=output_dir)
    
    try:
        results = agent.run()
        
        print("\n" + "=" * 60)
        print("RESULTS:")
        print(f"  Documents loaded: {results['documents_loaded']}")
        print(f"  Chunks created: {results['chunks_created']}")
        print(f"  NC documents parsed: {results['nc_documents']}")
        print(f"  DXF: {results['dxf_generated']}")
        print(f"  Excel: {results['excel_generated']}")
        print(f"  Validation: {results['validation']}")
        print("=" * 60)
        
        return 0
        
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
