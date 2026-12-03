"""Надёжность файла проекта: битые поля не роняют программу, запись не портит прежний файл."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from grid_substation_cad.core import project_io  # noqa: E402


class ProjectIoTest(unittest.TestCase):
    def test_broken_fields_are_cleaned(self):
        data = {
            "map_zoom": None,
            "substations": [
                {
                    "name": "А",
                    "voltage_kv": "220 кВ",
                    "scheme_code": "77",
                    "pos_scheme": None,
                    "transformers": {"count": "abc", "power_mva": "40"},
                    "switch_states": [1],
                    "custom_primitives": [["breaker"]],
                },
                "мусор",
            ],
            "lines": [
                {
                    "line_id": "ЛЭП 1",
                    "from_subsyst": 1,
                    "to_subsyst": 9,
                    "circuits_count": "2.0",
                    "length_manual_km": None,
                }
            ],
        }
        clean, notes = project_io.clean_project_data(data, {"5АН"})
        sub = clean["substations"][0]
        self.assertEqual(len(clean["substations"]), 1)
        self.assertEqual(sub["voltage_kv"], 220.0)
        self.assertEqual(sub["scheme_code"], "5АН")
        self.assertEqual(sub["pos_scheme"], {"x": 200.0, "y": 200.0})
        self.assertEqual(sub["transformers"]["power_mva"], 40.0)
        self.assertEqual(sub["transformers"]["count"], 1)
        self.assertIsNone(sub["custom_primitives"])
        self.assertEqual(sub["switch_states"], {})
        self.assertEqual(clean["lines"][0]["circuits_count"], 2)
        self.assertEqual(clean["lines"][0]["length_manual_km"], 15.0)
        self.assertEqual(clean["map_zoom"], 11)
        self.assertTrue(any("ЛЭП без ПС" in note for note in notes))

    def test_not_a_project(self):
        with self.assertRaises(ValueError):
            project_io.clean_project_data([])

    def test_failed_write_keeps_old_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "p.json")
            project_io.atomic_write_json(path, {"a": 1})
            with self.assertRaises(TypeError):
                project_io.atomic_write_json(path, {"a": object()})
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), {"a": 1})
            self.assertFalse(os.path.exists(path + ".tmp"))


if __name__ == "__main__":
    unittest.main()
