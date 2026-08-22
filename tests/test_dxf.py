"""
tests/test_dxf.py
Tests for DXF generation (DalotDXFGenerator) and Excel nomenclature.

Strategy:
  - Generate ONE DXF into a temp directory from a fixed dalot geometry +
    reinforcement schedule.
  - Re-open it with ezdxf and verify layers, entity types, style usage,
    callout labels, dimensions, and the nomenclature table content.
  - Clean up temp artifacts after the run.
"""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import tempfile
import shutil

import ezdxf

from src.ferraillage_generator import (
    DalotDXFGenerator,
    NomenclatureGenerator,
)

EXPECTED_LAYERS = ["CONCRETE", "REINFORCEMENT", "DIMENSIONS", "TEXT",
                   "NOMENCLATURE"]

DALOT_PARAMS = {
    "largeur": 1.5,
    "hauteur": 1.5,
    "epaisseur": 0.25,
    "enrobage": 0.04,
}

SCHEDULE = {
    "zones": [
        {
            "zone_id": "SUP",
            "position": "SUP",
            "description": "Reinforcement superieure (dalot)",
            "bar_diameter_mm": 10,
            "bar_count": 9,
            "bar_length_m": 1.58,
        },
        {
            "zone_id": "INF",
            "position": "INF",
            "description": "Reinforcement inferieure (dalot)",
            "bar_diameter_mm": 10,
            "bar_count": 9,
            "bar_length_m": 1.58,
        },
        {
            "zone_id": "LAT",
            "position": "LAT",
            "description": "Reinforcement laterale (dalot)",
            "bar_diameter_mm": 10,
            "bar_count": 9,
            "bar_length_m": 1.50,
        },
    ],
    "summary": {
        "total_bars": 27,
        "total_weight_kg": 74.0,
    },
}

_temp_dir = None
_dxf_path = None
_doc = None


def get_dxf_path():
    """Generate the DXF once into a temp file."""
    global _dxf_path, _temp_dir
    if _dxf_path is None:
        _temp_dir = tempfile.mkdtemp(prefix="test_dxf_")
        _dxf_path = os.path.join(_temp_dir, "ferraillage.dxf")
        DalotDXFGenerator().generate_dxf(
            _dxf_path, DALOT_PARAMS, SCHEDULE
        )
    return _dxf_path


def get_doc():
    """Read the generated DXF once."""
    global _doc
    if _doc is None:
        _doc = ezdxf.readfile(get_dxf_path())
    return _doc


def cleanup():
    """Remove generated temp artifacts."""
    global _doc, _dxf_path, _temp_dir
    _doc = None
    _dxf_path = None
    if _temp_dir and os.path.isdir(_temp_dir):
        shutil.rmtree(_temp_dir, ignore_errors=True)
    _temp_dir = None


def text_contents(msp):
    """All TEXT entity strings in modelspace."""
    return [entity.plain_text() for entity in msp.query("TEXT")]


class TestDXFLayers:
    """Tests 1: required DXF layers."""

    def test_all_five_layers_exist(self):
        doc = get_doc()
        for name in EXPECTED_LAYERS:
            assert name in doc.layers, f"Missing layer: {name}"

    def test_layer_colors(self):
        doc = get_doc()
        expected = {"CONCRETE": 7, "REINFORCEMENT": 1, "DIMENSIONS": 5,
                    "TEXT": 7, "NOMENCLATURE": 7}
        for name, color in expected.items():
            assert doc.layers.get(name).color == color, (
                f"Layer {name} wrong color"
            )


class TestTextEntities:
    """Test 2: TEXT entities with ENG style (Arial), no MTEXT."""

    def test_text_entities_use_eng_style(self):
        msp = get_doc().modelspace()
        texts = list(msp.query("TEXT"))
        assert len(texts) > 0, "No TEXT entities found"
        styles = {t.dxf.style for t in texts}
        assert styles == {"ENG"}, f"TEXT styles not all ENG: {styles}"

    def test_no_mtext_entities(self):
        msp = get_doc().modelspace()
        assert len(msp.query("MTEXT")) == 0, (
            "MTEXT must not be used (garbled glyph issue)"
        )

    def test_eng_style_font_is_arial(self):
        doc = get_doc()
        assert "ENG" in doc.styles, "Style ENG missing"
        assert doc.styles.get("ENG").dxf.font.lower() == "arial"


class TestReinforcementGeometry:
    """Tests 3, 4: reinforcement lines + concrete outline."""

    def test_reinforcement_lines_on_reinforcement_layer(self):
        msp = get_doc().modelspace()
        lines = list(msp.query('LINE[layer=="REINFORCEMENT"]'))
        nb_plan_bars = (SCHEDULE["zones"][0]["bar_count"]
                        + SCHEDULE["zones"][1]["bar_count"])
        assert len(lines) >= nb_plan_bars, (
            f"Expected >= {nb_plan_bars} rebar lines,"
            f" found {len(lines)}"
        )

    def test_cross_section_bar_circles_on_reinforcement_layer(self):
        msp = get_doc().modelspace()
        circles = list(msp.query('CIRCLE[layer=="REINFORCEMENT"]'))
        sup = SCHEDULE["zones"][0]["bar_count"]
        inf = SCHEDULE["zones"][1]["bar_count"]
        lat = SCHEDULE["zones"][2]["bar_count"]
        expected = sup + inf + 2 * lat
        assert len(circles) == expected, (
            f"Expected {expected} bar dots, found {len(circles)}"
        )

    def test_concrete_outline_exists_on_concrete_layer(self):
        msp = get_doc().modelspace()
        polylines = list(msp.query('LWPOLYLINE[layer=="CONCRETE"]'))
        assert len(polylines) == 4, (
            f"Expected 4 closed concrete outlines"
            f" (plan outer/inner + section outer/inner),"
            f" found {len(polylines)}"
        )

        def dims(pline):
            vertices = list(pline.get_points())
            assert len(vertices) == 4, "Outline is not a rectangle"
            xs = [v[0] for v in vertices]
            ys = [v[1] for v in vertices]
            return max(xs) - min(xs), max(ys) - min(ys)

        e = DALOT_PARAMS["epaisseur"]
        outer = (DALOT_PARAMS["largeur"], DALOT_PARAMS["hauteur"])
        inner = (outer[0] - 2 * e, outer[1] - 2 * e)
        outlines = [dims(p) for p in polylines]
        assert sum(
            abs(w - outer[0]) < 1e-6 and abs(h - outer[1]) < 1e-6
            for w, h in outlines
        ) == 2, "Expected exactly 2 outer outlines"
        assert sum(
            abs(w - inner[0]) < 1e-6 and abs(h - inner[1]) < 1e-6
            for w, h in outlines
        ) == 2, "Expected exactly 2 inner wall outlines"

    def test_hatching_present_on_concrete_layer(self):
        msp = get_doc().modelspace()
        hatch_lines = list(msp.query('LINE[layer=="CONCRETE"]'))
        assert len(hatch_lines) > 20, "Wall hatching lines missing"


class TestDimensionsAndCallouts:
    """Tests 5, 6: dimension entities + callout labels."""

    def test_dimension_entities_on_dimensions_layer(self):
        msp = get_doc().modelspace()
        dims = list(msp.query('DIMENSION[layer=="DIMENSIONS"]'))
        # largeur plan + hauteur plan + largeur section + hauteur section
        # + epaisseur wall thickness
        assert len(dims) == 5, f"Expected 5 dimensions, found {len(dims)}"

    def test_callout_labels_in_text_layer(self):
        msp = get_doc().modelspace()
        texts = text_contents(msp)
        for zone_id in ("SUP", "INF", "LAT"):
            zone = next(z for z in SCHEDULE["zones"]
                        if z["zone_id"] == zone_id)
            label = (f"HA{zone['bar_diameter_mm']}-{zone_id}"
                     f" - {zone['bar_count']} bars")
            assert label in texts, f"Callout missing: {label}"
            on_text_layer = any(
                t.dxf.layer == "TEXT"
                and t.plain_text() == label
                for t in msp.query("TEXT")
            )
            assert on_text_layer, f"Callout not on TEXT layer: {label}"

    def test_title_block_present(self):
        msp = get_doc().modelspace()
        texts = text_contents(msp)
        assert "PLAN DE FERRAILLAGE - DALOT" in texts
        subtitle = ("1.50 x 1.50 m - e = "
                    f"{DALOT_PARAMS['epaisseur']:.2f} m")
        assert subtitle in texts


class TestNomenclatureTable:
    """Test 7: nomenclature table matches the schedule."""

    def _table_texts(self):
        msp = get_doc().modelspace()
        return [
            t.plain_text()
            for t in msp.query('TEXT[layer=="NOMENCLATURE"]')
        ]

    def test_table_headers_present(self):
        texts = self._table_texts()
        for header in ["Repere", "Diametre (mm)", "Longueur (m)", "Nombre"]:
            assert header in texts, f"Table header missing: {header}"

    def test_zone_rows_match_schedule(self):
        texts = self._table_texts()
        for zone in SCHEDULE["zones"]:
            repere = f"HA{zone['bar_diameter_mm']}-{zone['zone_id']}"
            assert repere in texts, f"Nomenclature row missing: {repere}"
            diameter_str = str(zone["bar_diameter_mm"])
            length_str = f"{zone['bar_length_m']:.2f}"
            count_str = str(zone["bar_count"])
            assert diameter_str in texts
            assert length_str in texts
            assert count_str in texts

    def test_total_row_present(self):
        texts = self._table_texts()
        assert "TOTAL" in texts
        total_str = str(SCHEDULE["summary"]["total_bars"])
        assert total_str in texts


class TestNomenclatureGenerator:
    """Excel nomenclature API sanity checks."""

    def test_headers_constant(self):
        assert NomenclatureGenerator.HEADERS == [
            "Repere", "Diametre (mm)", "Longueur (m)", "Nombre",
            "Poids (kg)"
        ]

    def test_generate_excel_matches_schedule(self):
        global _temp_dir
        if _temp_dir is None:
            _temp_dir = tempfile.mkdtemp(prefix="test_dxf_")
        nom = NomenclatureGenerator()
        for zone in SCHEDULE["zones"]:
            repere = f"HA{zone['bar_diameter_mm']}-{zone['zone_id']}"
            nom.add_rebar(repere, zone["bar_diameter_mm"],
                          zone["bar_length_m"], zone["bar_count"])
        path = os.path.join(_temp_dir, "nomenclature.xlsx")
        result = nom.generate_excel(path)
        assert os.path.isfile(result)

        import openpyxl
        sheet = openpyxl.load_workbook(result).active
        all_rows = [[cell.value for cell in row]
                    for row in sheet.iter_rows(min_row=3)]
        rows = all_rows[:3]
        total_row = all_rows[-1]
        assert len(rows) == 3
        assert rows[0][0] == "HA10-SUP"
        assert rows[0][3] == 9
        assert abs(rows[0][4] - rows[1][4]) < 1e-9
        assert total_row[0] == "TOTAL"
        assert total_row[3] == SCHEDULE["summary"]["total_bars"]

    def test_add_rebar_list_and_from_params(self):
        nom = NomenclatureGenerator()
        nom.add_rebar_list([
            {"repere": "HA10-SUP", "diameter": 10, "length": 1.58,
             "count": 9},
        ])
        nom.generate_from_params({
            "inf": {"nb": 9, "length": 1.58, "diameter": 10},
        }, DALOT_PARAMS)
        assert len(nom.rebars) == 2
        assert nom.rebars[1]["repere"] == "HA10-INF"


def run_tests():
    """Run all tests and print results."""
    test_classes = [
        TestDXFLayers,
        TestTextEntities,
        TestReinforcementGeometry,
        TestDimensionsAndCallouts,
        TestNomenclatureTable,
        TestNomenclatureGenerator,
    ]

    total = 0
    passed = 0
    failed = 0
    errors = []

    try:
        for cls in test_classes:
            instance = cls()
            methods = sorted(
                m for m in dir(instance) if m.startswith("test_")
            )
            for method_name in methods:
                total += 1
                method = getattr(instance, method_name)
                try:
                    method()
                    passed += 1
                    print(f"  PASS  {cls.__name__}.{method_name}")
                except AssertionError as e:
                    failed += 1
                    errors.append((f"{cls.__name__}.{method_name}", str(e)))
                    print(f"  FAIL  {cls.__name__}.{method_name}: {e}")
                except Exception as e:
                    failed += 1
                    errors.append((f"{cls.__name__}.{method_name}",
                                   f"{type(e).__name__}: {e}"))
                    print(f"  ERROR {cls.__name__}.{method_name}: {e}")
    finally:
        cleanup()

    print()
    print(f"Results: {passed}/{total} passed, {failed} failed")
    if errors:
        print("Failures:")
        for name, msg in errors:
            print(f"  {name}: {msg}")

    return failed == 0


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
