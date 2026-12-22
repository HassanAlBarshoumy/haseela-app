"""بوابة ruff على الملفات اللي الفرع غيّرها — مقارنة بعدد `main`، مش صفر مطلق.

القاعدة (``docs/delivery.md`` قسم ١٤ في المستودع الخاص):

- **ملف جديد** (مش موجود على ``origin/main``) → لازم يبقى نضيف تمامًا. ده اللي
  بيمسك ملف جديد داخل بمخالفة زي ``I001``.
- **ملف موجود** → عدد مخالفاته ما يزيدش عن عدده على ``main``. نزل = تحسّن،
  زي ما هو = مسموح، زاد = فشل.

ليه مش صفر مطلق على كل ملف متغيّر: الشجرة فيها ٤٠٢ مخالفة قديمة في ٢١٠ ملف،
وإصلاح عيب عاجل في ملف قديم ما ينفعش يبقى رهينة تنظيف شكلي.

**السجل العام:** السكربت ما بيطبعش مسارات. بيطبع اسم الملف بس (من غير مجلدات)
مع العددين والكود، عشان الفشل يبقى قابل للإصلاح من غير ما ينشر شجرة المستودع.

بيتنادى من ``.github/workflows/ci-sharded.yml`` جوه ``src`` بعد
``git fetch --depth=1 origin main``.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = "origin/main"
CONFIG = "pyproject.toml"
# سطر من مخرجات ``--output-format concise``: ``<path>:<line>:<col>: <CODE> <text>``.
# المسار بيتقري بمطابقة غير جشعة لحد ``:<رقم>:<رقم>:`` — على ويندوز المسار نفسه
# فيه ``:`` (``C:\...``)، فالتقسيم على أول ``:`` بيرجّع "C" وبيضيّع الملف.
FINDING = re.compile(r"^(?P<path>.+?):\d+:\d+: (?P<code>[A-Z]+[0-9]+)")
# عدّ ruff نفسه في آخر المخرجات؛ بيستخدم كتحقق إن كل سطر اتقري.
REPORTED_TOTAL = re.compile(r"^Found (\d+) error")
SKIP_PREFIXES = ("third_party/",)


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False)


def _normalise(path: str) -> str:
    """مقارنة المسارات موحّدة: ويندوز بيطبع backslash ولينكس slash."""
    return path.replace("\\", "/").removeprefix("./")


def _ruff_codes(paths: list[str]) -> dict[str, list[str]]:
    """أكواد المخالفات لكل مسار كما طبعه ruff (مفتاح مطبَّع).

    بيتحقق إن عدد الأسطر المقروءة = العدد اللي ruff نفسه قاله، عشان سطر ما
    يضيعش في الصمت لو الشكل اتغيّر.
    """
    if not paths:
        return {}
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--config", CONFIG, "--output-format", "concise", *paths],
        capture_output=True,
        text=True,
        check=False,
    )
    found: dict[str, list[str]] = {}
    parsed = 0
    reported = 0
    for line in result.stdout.splitlines():
        total = REPORTED_TOTAL.match(line.strip())
        if total is not None:
            reported = int(total.group(1))
            continue
        match = FINDING.match(line)
        if match is None:
            continue
        parsed += 1
        found.setdefault(_normalise(match.group("path")), []).append(match.group("code"))
    if parsed != reported:
        print("تعذّر قراءة مخرجات ruff كاملة: اتقرأ %d سطر وruff قال %d" % (parsed, reported))
        raise SystemExit(1)
    return found


def _changed_files() -> list[str]:
    diff = _git("diff", "--name-only", BASE, "HEAD", "--", "*.py")
    if diff.returncode != 0:
        print("تعذّر حساب الملفات المتغيّرة مقابل %s: %s" % (BASE, diff.stderr.strip()))
        raise SystemExit(1)
    files = []
    for name in diff.stdout.split():
        if name.startswith(SKIP_PREFIXES) or not Path(name).is_file():
            continue
        files.append(name)
    return files


def _require_base() -> None:
    """الـref الأساسي لازم يكون موجود؛ غيابه فشل بصوت عالي مش مقارنة مع صفر."""
    probe = _git("rev-parse", "--verify", BASE + "^{commit}")
    if probe.returncode != 0:
        print("تعذّر الوصول إلى %s: %s" % (BASE, probe.stderr.strip() or "مفيش مرجع"))
        raise SystemExit(1)


def _base_blob(path: str) -> bytes | None:
    """محتوى الملف على ``main``، أو ``None`` لو مش موجود هناك أصلًا.

    الوجود بيتحدد بـ``git ls-tree``: مخرجاته فاضية = الملف جديد فعلًا.
    أي فشل في الأوامر نفسها (ref ناقص، كائن تالف) **بيفشّل البوابة بصوت
    عالي**. لو عدّينا الفشل على إنه «ملف جديد»، البوابة بتكذب: ملف قديم
    مش هيقارن بعدده على main، والقياس كله بيضيع.
    """
    listed = _git("ls-tree", "-r", "--name-only", BASE, "--", path)
    if listed.returncode != 0:
        print("تعذّر قراءة شجرة %s: %s" % (BASE, listed.stderr.strip() or "فشل ls-tree"))
        raise SystemExit(1)
    if not listed.stdout.strip():
        return None
    shown = subprocess.run(["git", "show", "%s:%s" % (BASE, path)], capture_output=True, check=False)
    if shown.returncode != 0:
        print(
            "تعذّر قراءة نسخة %s من %s: %s"
            % (Path(path).name, BASE, shown.stderr.decode("utf-8", "replace").strip())
        )
        raise SystemExit(1)
    return shown.stdout


def _base_findings(files: list[str], scratch: Path) -> tuple[dict[str, list[str]], list[str]]:
    """نسخة main من كل ملف في مجلد مؤقت، وruff عليها بنفس الإعدادات.

    بيرجّع (المخالفات لكل ملف بالاسم الأصلي، الملفات اللي مش موجودة على main).
    """
    mapping: dict[str, str] = {}
    new_files: list[str] = []
    for index, name in enumerate(files):
        blob = _base_blob(name)
        if blob is None:
            new_files.append(name)
            continue
        target = scratch / ("%04d_%s" % (index, Path(name).name))
        target.write_bytes(blob)
        mapping[_normalise(str(target))] = name
    found = _ruff_codes(list(mapping))
    return {mapping[key]: codes for key, codes in found.items()}, new_files


def main() -> int:
    _require_base()
    files = _changed_files()
    print("ملفات بايثون المتغيّرة: %d" % len(files))
    if not files:
        print("بوابة ruff للمتغيّر: PASS (مفيش ملفات بايثون اتغيّرت)")
        return 0

    live_codes = _ruff_codes(files)
    live = {name: live_codes.get(_normalise(name), []) for name in files}
    with tempfile.TemporaryDirectory() as scratch_name:
        base, new_files = _base_findings(files, Path(scratch_name))

    regressions: list[tuple[str, int, int, list[str]]] = []
    dirty_new: list[tuple[str, list[str]]] = []
    for name in files:
        live_codes = live.get(name, [])
        if name in new_files:
            if live_codes:
                dirty_new.append((name, live_codes))
            continue
        before = len(base.get(name, []))
        if len(live_codes) > before:
            regressions.append((name, before, len(live_codes), live_codes))

    print("ملفات جديدة: %d | ملفات زادت مخالفاتها: %d" % (len(new_files), len(regressions)))

    failed = False
    if dirty_new:
        failed = True
        for name, codes in dirty_new:
            print(
                "ملف جديد مش نضيف: %s — %d مخالفة (%s)"
                % (Path(name).name, len(codes), ", ".join(sorted(set(codes))))
            )
    if regressions:
        failed = True
        for name, before, after, codes in regressions:
            print(
                "زادت المخالفات: %s — كان %d، بقى %d (%s)"
                % (Path(name).name, before, after, ", ".join(sorted(set(codes))))
            )
    if failed:
        print("بوابة ruff للمتغيّر: FAIL — صلّح الملف في الفرع. مفيش --fix في الـCI.")
        return 1
    print("بوابة ruff للمتغيّر: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
