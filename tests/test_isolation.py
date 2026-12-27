"""What the tests leave behind (_isolation.py): each run's own folder goes at its end, and one it
couldn't remove goes at the start of a later run. Never another run's that may still be going, and
nothing else in the temporary folder."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolation  # noqa: E402


class LeftFoldersTests(unittest.TestCase):
    def test_only_old_test_folders_go(self) -> None:
        temp = Path(tempfile.mkdtemp())
        old = time.time() - _isolation.OVER_S - 60
        for name in ("gdquiet-tests-old", "gdquiet-tests-now", "someone-elses", "gdquiet_tools"):
            (temp / name / "Temp").mkdir(parents=True)
            kept = temp / name / "Temp" / "read-only.txt"
            kept.write_text("x", encoding="utf-8")
            kept.chmod(stat.S_IREAD)
            if name != "gdquiet-tests-now":
                os.utime(temp / name, (old, old))
        (temp / "gdquiet-tests-a-file").write_text("x", encoding="utf-8")
        os.utime(temp / "gdquiet-tests-a-file", (old, old))
        _isolation._clean_up_old(str(temp))
        self.assertEqual(sorted(p.name for p in temp.iterdir()), ["gdquiet-tests-a-file", "gdquiet-tests-now", "gdquiet_tools", "someone-elses"])
        _isolation._clean_up_old(str(temp / "not there"))   # (nothing to do, and no error)

    def test_this_run_has_a_folder_of_its_own(self) -> None:
        own = Path(os.environ["GDQUIET_TEST_APPDATA"])
        self.assertTrue(own.name.startswith(_isolation.PREFIX))
        self.assertTrue(Path(tempfile.gettempdir()).is_relative_to(own))


if __name__ == "__main__":
    unittest.main()
