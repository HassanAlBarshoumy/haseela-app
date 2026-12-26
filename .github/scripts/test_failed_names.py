"""failed_names.py: أسماء التستات الفاشلة من report.xml."""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent

REPORT = """<testsuites><testsuite>
  <testcase classname="tests.test_a" file="tests/test_a.py" name="test_x"><failure/></testcase>
  <testcase classname="tests.test_b" file="tests/test_b.py" name="test_y"><error/></testcase>
  <testcase classname="tests.test_c" file="tests/test_c.py" name="test_z"/>
</testsuite></testsuites>
"""


def _run(tmp_path, report_text):
    report = tmp_path / "report.xml"
    report.write_text(report_text, encoding="utf-8")
    out = tmp_path / "failed.txt"
    result = subprocess.run(
        [sys.executable, str(HERE / "failed_names.py"), str(report), str(out)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return out.read_text(encoding="utf-8").splitlines()


def test_only_failures_and_errors_are_listed(tmp_path):
    assert _run(tmp_path, REPORT) == [
        "failure tests/test_a.py::test_x",
        "error tests/test_b.py::test_y",
    ]


def test_a_missing_report_says_so_instead_of_crashing(tmp_path):
    lines = _run(tmp_path, "not xml at all")
    assert lines and lines[0].startswith("no readable report")
