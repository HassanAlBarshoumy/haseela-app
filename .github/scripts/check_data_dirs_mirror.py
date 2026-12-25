#!/usr/bin/env python3
"""فحص المرآة السريع: كل ملف في مجلدات البيانات لازم يكون مغطّى بأمر نسخ في ``build.yml``.

**ليه الملف ده موجود.** ``check_bundle_complete.py`` بيمسك الملف الناقص، بس
بعد **بناء كامل** — يعني الغلطة بتتكلف بناء (دقايق) عشان تبان. والحارس اللي
جوه ``build.yml`` بيقرا نص السكربت نفسه، فهو بيثق في النص.

الملف ده بيقيس نفس قاعدة المرآة (القاعدة ٣ في ``check_bundle_complete.py``:
كل ملف في ``resources`` و``locales`` و``lib`` و``bin`` و``third_party``) بس
**على النية مش على الناتج**: بيقرا أوامر النسخ من ``build.yml`` ويقارنها
بملفات المصدر الفعلية. سريع (ثانية، بلا بناء)، فبيشتغل في البوابة على كل
مرجع.

**تفصيلة حقيقية في الأداة دي:** ``--include-data-dir`` بينسخ **بيانات** بس،
وما بيشحنهاش ملفات ``.py`` و``.pyd`` و``.dll`` و``.exe``. عشان كده أي ملف من
النوع ده لازم يكون ليه أمر صريح (``--include-data-files`` أو ``Copy-Item``)،
ولو مفيش، الفحص بيفشل باسمه — ده بالظبط اللي كان هيسمّي ``barq.dll`` و
``UniversalSpeech/*.dll`` و``bin/HaseelaActivate.exe`` قبل البناء.

الاستخدام::

    python3 .github/scripts/check_data_dirs_mirror.py \\
        --build-yml .github/workflows/build.yml --source src
"""

from __future__ import annotations

import argparse
import contextlib
import fnmatch
import pathlib
import re
import sys

# نفس مجلدات ``check_bundle_complete.py``: دول بيتشحنوا كاملين.
DATA_DIRS = ("resources", "locales", "lib", "bin", "third_party")

# امتدادات ``--include-data-dir`` بيرفضها (كود مش بيانات)، فمحتاجة أمر صريح.
CODE_EXTS = {".py", ".pyd", ".dll", ".exe"}

# مش ملفات حزمة: كاش المفسّر وملفات مؤقتة.
SKIP_PARTS = {"__pycache__", ".mypy_cache", ".pytest_cache"}
SKIP_SUFFIXES = {".pyc", ".pyo"}


def read_directives(text: str) -> tuple[set[str], list[str], list[str]]:
    """مجلدات البيانات، وglobs الملفات، ومصادر ``Copy-Item`` — كلها من نص السكربت."""
    dirs = {m for m in re.findall(r"--include-data-dir=([^=\s\\`\"']+)=", text)}
    globs = [m for m in re.findall(r"--include-data-files=([^=\s\\`\"']+)=", text)]
    copies: list[str] = []
    for match in re.finditer(r"Copy-Item\s+(?:-LiteralPath\s+)?[\"']?([^\s\"'`]+)", text):
        src = match.group(1)
        if src.startswith("src/"):
            copies.append(src[len("src/") :])
    return dirs, globs, copies


def glob_match(pattern: str, rel: str) -> bool:
    """مطابقة بمسارات: ``*`` ما بتعدّيش ``/`` — نفس دلالة glob في نظام الملفات."""
    pat_parts = pattern.split("/")
    rel_parts = rel.split("/")
    if len(pat_parts) != len(rel_parts):
        return False
    return all(fnmatch.fnmatchcase(r, p) for p, r in zip(pat_parts, rel_parts))


def is_covered(rel: str, dirs: set[str], globs: list[str], copies: list[str]) -> bool:
    top, _, _rest = rel.partition("/")
    suffix = pathlib.PurePosixPath(rel).suffix.lower()
    if top in dirs and suffix not in CODE_EXTS:
        return True
    if any(glob_match(g, rel) for g in globs):
        return True
    return any(glob_match(c, rel) for c in copies)


def uncovered(source: pathlib.Path, dirs: set[str], globs: list[str], copies: list[str]) -> tuple[list[str], int]:
    """الملفات اللي مفيش أمر نسخ بيغطيها، وعدد الملفات اللي اتفحصت."""
    bad: list[str] = []
    seen = 0
    for name in DATA_DIRS:
        root = source / name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if SKIP_PARTS & set(path.parts) or path.suffix.lower() in SKIP_SUFFIXES:
                continue
            seen += 1
            rel = path.relative_to(source).as_posix()
            if not is_covered(rel, dirs, globs, copies):
                bad.append(rel)
    return bad, seen


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(Exception):
                reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="مرآة مجلدات البيانات مع أوامر النسخ في build.yml")
    parser.add_argument("--build-yml", required=True, help="مسار build.yml")
    parser.add_argument("--source", required=True, help="جذر المصدر (فيه resources وlib ...)")
    args = parser.parse_args(argv)

    text = pathlib.Path(args.build_yml).read_text(encoding="utf-8")
    dirs, globs, copies = read_directives(text)
    bad, seen = uncovered(pathlib.Path(args.source), dirs, globs, copies)
    print(f"مرآة البيانات: {seen} ملف اتفحص، {len(bad)} مش مغطّى (مجلدات: {', '.join(sorted(dirs))})")
    if bad:
        print("الملفات دي مفيش أمر نسخ بيشحنها في build.yml — الحزمة هتطلع ناقصة:")
        for rel in bad:
            print(f"  - {rel}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
