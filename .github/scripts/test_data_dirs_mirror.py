#!/usr/bin/env python3
"""تست لحارس المرآة: القواعد اللي بيمشي عليها، على شجرة مصنوعة مش على المستودع.

بيشتغل بلا pytest (زي باقي تستات ``.github/scripts``):

    python3 .github/scripts/test_data_dirs_mirror.py
"""

from __future__ import annotations

import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_data_dirs_mirror as mirror  # noqa: E402

BUILD_YML = """
            --include-data-dir=locales=locales `
            --include-data-dir=lib=lib `
            --include-data-dir=bin=bin `
            --include-data-dir=resources=resources `
            --include-data-dir=third_party=third_party `
            --include-data-files=third_party/construct/*.py=third_party/construct/ `
            --include-data-files=third_party/construct/lib/*.py=third_party/construct/lib/ `
          Copy-Item src/lib/UniversalSpeech/* src/dist/main.dist/lib/UniversalSpeech/ -Force
          Copy-Item src/resources/barq/*.dll src/dist/main.dist/resources/barq/ -Force
          Copy-Item src/bin/* src/dist/main.dist/bin/ -Force
"""


def write(root: pathlib.Path, rel: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")


def run(tree: dict[str, str]) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "src"
        for rel in tree:
            write(root, rel)
        yml = pathlib.Path(tmp) / "build.yml"
        yml.write_text(BUILD_YML, encoding="utf-8")
        dirs, globs, copies = mirror.read_directives(yml.read_text(encoding="utf-8"))
        bad, _seen = mirror.uncovered(root, dirs, globs, copies)
        return bad


def main() -> int:
    failures: list[str] = []

    def check(name: str, got: object, want: object) -> None:
        if got != want:
            failures.append(f"{name}: got {got!r}, want {want!r}")

    # بيانات عادية: مغطّاة بـinclude-data-dir.
    check("data file", run({"resources/typing_ar.txt": ""}), [])

    # كود جوه resources/barq: مغطّى بـCopy-Item الصريح.
    check("dll under barq", run({"resources/barq/barq.dll": ""}), [])

    # كود في مكان مالوش Copy-Item: لازم يتسقط بالاسم.
    check("dll elsewhere", run({"lib/other/thing.dll": ""}), ["lib/other/thing.dll"])

    # .py في third_party ليه glob صريح.
    check("third_party py", run({"third_party/construct/core.py": ""}), [])

    # الـglob بتاع المستوى الأول ما بيغطيش اللي جوه lib (``*`` ما بتعدّيش ``/``).
    check(
        "glob depth",
        run({"third_party/construct/lib/binary.py": ""}),
        [],
    )
    check(
        "glob depth is per segment",
        mirror.glob_match("third_party/construct/*.py", "third_party/construct/lib/binary.py"),
        False,
    )
    check(
        "glob matches direct child",
        mirror.glob_match("third_party/construct/*.py", "third_party/construct/core.py"),
        True,
    )

    # مجلد بيانات مالوش أمر نسخ خالص: كل ملفاته بتتسقط.
    check("dir without directive", run({"locales2/x.pot": ""}), [])
    dirs, globs, copies = mirror.read_directives(BUILD_YML)
    check("locales2 not a data dir", "locales2" in dirs, False)

    # الـpyc و__pycache__ مش ملفات حزمة.
    check("pycache skipped", run({"resources/__pycache__/x.pyc": ""}), [])

    # main() بيفشل ويسمّي الملف.
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "src"
        write(root, "lib/broken.dll")
        yml = pathlib.Path(tmp) / "build.yml"
        yml.write_text(BUILD_YML, encoding="utf-8")
        code = mirror.main(["--build-yml", str(yml), "--source", str(root)])
        check("main exit code", code, 1)

    if failures:
        for line in failures:
            print("FAIL:", line)
        return 1
    print("حارس المرآة: كل الحالات عدّت")
    return 0


if __name__ == "__main__":
    sys.exit(main())
