from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "collect_component_popularity.py"
SPEC = importlib.util.spec_from_file_location("collect_component_popularity", SCRIPT)
assert SPEC and SPEC.loader
POPULARITY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POPULARITY)


class ComponentPopularityTests(unittest.TestCase):
    def test_named_mpn_columns_are_parsed_and_generic_rows_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            bom = Path(directory) / "1-click-bom.tsv"
            bom.write_text(
                "References\tQty\tDescription\tManufacturer Part Number\tManufacturer\n"
                "U1\t1\top amp\tLM358DR\tTexas Instruments\n"
                "R1\t1\t10k 0603\tgeneric\t\n"
                "D1\t1\tdiode\t1N4148WS; 1N4148W\tDiodes Inc.\n",
                encoding="utf-8",
            )
            records = POPULARITY.parse_bom(bom)
        self.assertEqual(records, [
            ("LM358DR", "Texas Instruments"),
            ("1N4148WS", "Diodes Inc."),
            ("1N4148W", "Diodes Inc."),
        ])

    def test_each_project_contributes_once_and_owners_are_distinct(self) -> None:
        projects = [
            {
                "url": "https://github.com/team-a/board-one", "owner": "team-a", "revision": "a" * 40,
                "components": [{"mpn": "LM358DR", "manufacturers": ["Texas Instruments"]}],
            },
            {
                "url": "https://github.com/team-b/board-two", "owner": "team-b", "revision": "b" * 40,
                "components": [{"mpn": "lm358dr", "manufacturers": ["TI"]}],
            },
        ]
        candidate = POPULARITY.aggregate(projects, "test corpus", "2026-07-18T00:00:00Z")[0]
        self.assertEqual(candidate["project_count"], 2)
        self.assertEqual(candidate["owner_count"], 2)
        self.assertEqual(candidate["score"], 2002)

    def test_bom_path_cannot_escape_repository(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "kitspace.yaml").write_text("bom: ../outside.tsv\n", encoding="utf-8")
            outside = root.parent / "outside.tsv"
            outside.write_text("MPN\nLM358DR\n", encoding="utf-8")
            try:
                self.assertEqual(POPULARITY.configured_bom_paths(root), [])
            finally:
                outside.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
