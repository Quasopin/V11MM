"""Рекомендации по ПС при подключении ЛЭП: правила СТО и ПУЭ без окна."""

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


def sub(n, code, transformers=2, load="Коммунально-бытовая"):
    item = SubstationModel(n, f"ПС {n}", 110)
    item.update_scheme(code, 110)
    item.transformers["count"] = transformers
    item.loads["type"] = load
    return item


class RecommendationTests(unittest.TestCase):
    def test_overflow_offers_next_scheme(self):
        a, b = sub("1", "3Н", 1), sub("2", "9")
        project = project_with(a, b)
        project.add_line(PowerLineModel("Л1", "", "1", "2"))
        advice = R.capacity_advice(project, a, extra_lines=1)
        self.assertEqual(advice[0].level, R.ERROR)
        self.assertEqual(advice[0].scheme, "6")

    def test_single_supply_category_one_is_error(self):
        a, b = sub("1", "9", 2, "Промышленная"), sub("2", "9")
        project = project_with(a, b)
        project.add_line(PowerLineModel("Л1", "", "1", "2"))
        levels = [item.level for item in R.reliability_advice(project, a)]
        self.assertIn(R.ERROR, levels)

    def test_category_three_needs_nothing(self):
        a, b = sub("1", "3Н", 1, "Сельскохозяйственная"), sub("2", "3Н", 1, "Сельскохозяйственная")
        project = project_with(a, b)
        project.add_line(PowerLineModel("Л1", "", "1", "2"))
        self.assertEqual(R.substation_advice(project, a), [])

    def test_empty_cell_in_bridge(self):
        a, b = sub("1", "5Н"), sub("2", "9")
        project = project_with(a, b)
        project.add_line(PowerLineModel("Л1", "", "1", "2"))
        advice = R.capacity_advice(project, a)
        self.assertEqual(advice[0].level, R.WARNING)
        self.assertIn("без ЛЭП: 1", advice[0].text)


if __name__ == "__main__":
    unittest.main()
