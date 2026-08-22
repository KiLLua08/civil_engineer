"""
splitter.py - Deterministic project splitting.

Splits COMPLETE projects into development/validation/blind_test.
Only COMPLETE projects participate. Partial projects are excluded.

Split sizes (17 complete projects):
  DEVELOPMENT = 12
  VALIDATION  = 3
  BLIND TEST  = 2

The split is at PROJECT level. Each project keeps CO + NC + FR together.
Historical FR files are evaluation references, NOT generation inputs.
"""
import json
from pathlib import Path
from typing import Dict, List, Tuple

from .project_index import CompletenessStatus

COMPLETE_PROJECT_COUNT = 17
DEV_COUNT = 12
VAL_COUNT = 3
TEST_COUNT = 2


def split_projects(records: List[Dict]) -> Tuple[List[Dict], List[Dict], List[Dict]]:
    """
    Split complete projects into development/validation/blind_test.

    Hard invariants:
      - Only complete projects are split
      - Exactly 12 development, 3 validation, 2 blind test
      - No project appears in more than one split
      - Union of all splits == all complete projects
      - Partial projects are excluded entirely

    Returns (development, validation, blind_test).
    """
    complete = [r for r in records if r["status"] == "complete"]
    partial = [r for r in records if r["status"] != "complete"]

    assert len(complete) == COMPLETE_PROJECT_COUNT, \
        f"Expected {COMPLETE_PROJECT_COUNT} complete projects, found {len(complete)}"

    sorted_complete = sorted(complete, key=lambda r: r["project_id"])

    development = sorted_complete[:DEV_COUNT]
    validation = sorted_complete[DEV_COUNT:DEV_COUNT + VAL_COUNT]
    blind_test = sorted_complete[DEV_COUNT + VAL_COUNT:]

    assert len(development) == DEV_COUNT, \
        f"Expected {DEV_COUNT} development projects, got {len(development)}"
    assert len(validation) == VAL_COUNT, \
        f"Expected {VAL_COUNT} validation projects, got {len(validation)}"
    assert len(blind_test) == TEST_COUNT, \
        f"Expected {TEST_COUNT} blind test projects, got {len(blind_test)}"

    dev_ids = {r["project_id"] for r in development}
    val_ids = {r["project_id"] for r in validation}
    test_ids = {r["project_id"] for r in blind_test}

    assert len(dev_ids & val_ids) == 0, "development and validation overlap"
    assert len(dev_ids & test_ids) == 0, "development and blind_test overlap"
    assert len(val_ids & test_ids) == 0, "validation and blind_test overlap"

    all_ids = dev_ids | val_ids | test_ids
    complete_ids = {r["project_id"] for r in complete}
    assert all_ids == complete_ids, \
        f"Split union does not match complete projects. Missing: {complete_ids - all_ids}, Extra: {all_ids - complete_ids}"

    assert len(partial) <= 1, \
        f"Expected 0-1 partial projects, found {len(partial)}"
    if partial:
        partial_ids = {r["project_id"] for r in partial}
        assert partial_ids.isdisjoint(all_ids), \
            f"Partial projects appear in splits: {partial_ids & all_ids}"

    return development, validation, blind_test


def save_split(records: List[Dict], output_dir: str = "./output") -> Dict[str, Path]:
    """
    Save project split to JSON files.

    Creates:
    - development_projects.json (12 projects)
    - validation_projects.json (3 projects)
    - blind_test_projects.json (2 projects)
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    dev, val, test = split_projects(records)

    files = {}
    for name, data in [
        ("development_projects.json", dev),
        ("validation_projects.json", val),
        ("blind_test_projects.json", test),
    ]:
        filepath = output_path / name
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        files[name] = filepath
        print(f"[SPLIT] {name}: {len(data)} projects")

    return files
