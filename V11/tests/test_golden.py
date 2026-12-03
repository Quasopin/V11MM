"""Сверка поведения программы с эталонным снимком tests/golden.

Эталон снимается скриптом golden_snapshot.py до изменения кода, отдельно
для каждой системы: tests/golden/core-linux.json, gui-linux.json и так далее.
Снимок окна проверяется только при наличии экрана, в облаке через xvfb-run.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden"


def take_snapshot(*flags):
    with tempfile.TemporaryDirectory() as tmp:
        target = os.path.join(tmp, "snapshot.json")
        subprocess.run(
            [sys.executable, str(HERE / "golden_snapshot.py"), *flags, target],
            check=True,
            timeout=900,
        )
        with open(target, encoding="utf-8") as handle:
            return json.load(handle)


class GoldenSnapshotTests(unittest.TestCase):
    maxDiff = None

    def compare(self, name, *flags):
        path = GOLDEN / f"{name}-{sys.platform}.json"
        if not path.exists():
            self.skipTest(f"нет эталона для {sys.platform}")
        with open(path, encoding="utf-8") as handle:
            expected = json.load(handle)
        actual = take_snapshot(*flags)
        changed = sorted(k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k))
        self.assertEqual(changed, [], "изменились результаты: " + ", ".join(changed))

    def test_core_matches_golden(self):
        self.compare("core")

    @unittest.skipUnless(os.environ.get("DISPLAY") or sys.platform == "win32", "нет экрана")
    # Шрифты и размеры окна зависят от системы, поэтому эталон хранится отдельно для каждой.
    def test_gui_matches_golden(self):
        self.compare("gui", "--gui")


if __name__ == "__main__":
    unittest.main()
