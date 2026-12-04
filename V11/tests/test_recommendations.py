"""Рекомендации по ПС при подключении ЛЭП: правила СТО без окна."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from grid_substation_cad.core import recommendations as R  # noqa: E402
from grid_substation_cad.core.models import PowerLineModel, SubstationModel  # noqa: E402
from grid_substation_cad.core.project import ProjectModel  # noqa: E402


def project_with(*subs):
    project = ProjectModel()
    project.substations, project.lines = [], []
    for sub in subs:
        project.add_substation(sub)
    return project


def sub(n, code, transformers=2):
    item = SubstationModel(n, f"ПС {n}", 110)
    item.update_scheme(code, 110)
    item.transformers["count"] = transformers
    return item


class RecommendationTests(unittest.TestCase):
    def test_overflow_offers_next_scheme(self):
        a, b = sub("1", "3Н", 1), sub("2", "9")
        project = project_with(a, b)
        project.add_line(PowerLineModel("Л1", "", "1", "2"))
        advice = R.capacity_advice(project, a, extra_lines=1)
        self.assertEqual(advice[0].level, R.ERROR)
        self.assertEqual(advice[0].scheme, "6")

    def test_empty_cell_in_bridge(self):
        a, b = sub("1", "5Н"), sub("2", "9")
        project = project_with(a, b)
        project.add_line(PowerLineModel("Л1", "", "1", "2"))
        advice = R.capacity_advice(project, a)
        self.assertEqual(advice[0].level, R.WARNING)
        self.assertIn("без ЛЭП: 1", advice[0].text)


if __name__ == "__main__":
    unittest.main()
