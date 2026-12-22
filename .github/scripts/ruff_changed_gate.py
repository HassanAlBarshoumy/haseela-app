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

**حدود الفحص (اقرأها قبل ما تعتمد عليه).** تلات حدود، وكلها مقصودة:

١. **ملف مش متغيّر ومش بيتستورد من أي ملف متغيّر: مش بيتفحص خالص.** البوابة
   على المتغيّر بس — مش على الشجرة.
٢. **ملف مستورد من ملف متغيّر: بيتفحص ضمنًا**، لأن استيراد المتغيّر بيستورد
   اللي هو بيستورده. يعني خطأ استيراد في ملف قديم بيمسك لو ملف متغيّر بيستورده.
٣. **الاستيراد المتأخر (جوّه دالة) مش بيتمسك:** `import` أو استخدام اسم جديد
   جوه دالة مش بيشوفه لحد ما الدالة تتشغّل.

البوابة دي بتغطي أخطاء **وقت الاستيراد** بس — مش تشغيل التطبيق، ومش كل ملف
في الشجرة.

**TODO(branch-protection):** `main` في هذا المستودع **بيقبل دفع مباشر** (اتعمل
أكتر من مرة أثناء بناء البوابة نفسها). يعني البوابة دي **نصيحة مش حاكم**: أي حد
أو أي وكيل يقدر يتخطاها بـ`git push`. الحل المعتاد حماية فرع على `main` تمنع
الدفع المباشر وتطلب مرور الفحوصات — **وقرار المستودع لصاحبه، مش للوكيل**.
لحد ساعتها القاعدة: دفع مباشر على `main` للتغييرات اللي **مش كود منتج** بس
(تعليقات، توثيق، إعدادات)، ومش لتغيير سلوك.
"""

from __future__ import annotations

import re
import shutil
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


# مسار git الكامل: `S607` بيمنع تشغيل برنامج بمسار جزئي، والمسار الجزئي بيتحل
# من PATH اللي مش مضمون في الرانر. لو git مش موجود، الفحص بيفشل بصوت عالي.
GIT = shutil.which("git")


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    if GIT is None:
        print("git مش موجود على الرانر — مش ممكن مقارنة الفرع بـmain")
        raise SystemExit(1)
    # noqa: S603 — الوسائط أسماء ملفات من `git diff` جوّه المستودع، مش مدخل خارجي.
    return subprocess.run([GIT, *args], capture_output=True, text=True, check=False)  # noqa: S603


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
    # noqa: S603 — الوسائط مسارات من `git diff`، والتشغيل بـsys.executable مش بمسار جزئي.
    result = subprocess.run(  # noqa: S603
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
        print(f"تعذّر قراءة مخرجات ruff كاملة: اتقرأ {parsed} سطر وruff قال {reported}")
        raise SystemExit(1)
    return found


def _changed_files() -> list[str]:
    diff = _git("diff", "--name-only", BASE, "HEAD", "--", "*.py")
    if diff.returncode != 0:
        print(f"تعذّر حساب الملفات المتغيّرة مقابل {BASE}: {diff.stderr.strip()}")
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
        print(f"تعذّر الوصول إلى {BASE}: {probe.stderr.strip() or 'مفيش مرجع'}")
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
        print(f"تعذّر قراءة شجرة {BASE}: {listed.stderr.strip() or 'فشل ls-tree'}")
        raise SystemExit(1)
    if not listed.stdout.strip():
        return None
    # noqa: S603 — الوسيط مسار نسبي جه من `git diff`، مش مدخل خارجي.
    shown = subprocess.run([GIT or "git", "show", f"{BASE}:{path}"], capture_output=True, check=False)  # noqa: S603
    if shown.returncode != 0:
        print(
            f"تعذّر قراءة نسخة {Path(path).name} من {BASE}: {shown.stderr.decode('utf-8', 'replace').strip()}"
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
        target = scratch / f"{index:04d}_{Path(name).name}"
        target.write_bytes(blob)
        mapping[_normalise(str(target))] = name
    found = _ruff_codes(list(mapping))
    return {mapping[key]: codes for key, codes in found.items()}, new_files



# ─────────────── فحص الاستيراد: التنميط والـlint مش بيشغّلوا الكود ───────────────
#
# ملف زي `book_search.py` كان فيه `_worker: "BookSearchWorker | None"` والاسم
# معرّف بعده بـ٣٨٠ سطر. `ruff --fix` بيشيل التنصيص، والملف بيرمي `NameError`
# عند الاستيراد — و`ruff check` نفسه ما بيقولش حاجة. الفحص هنا بيستورد كل ملف
# الفرع غيّره في عملية منفصلة، فبيلقط أخطاء وقت الاستيراد اللي محدش شايفها.

IMPORT_TIMEOUT_SECONDS = 60
IMPORT_SKIP_PREFIXES = ("tests/", "scripts/", "third_party/")


def _module_name(path: str) -> str:
    """مسار ملف ← اسم موديول قابل للاستيراد (ui/windows/update.py ← ui.windows.update)."""
    stem = path.removesuffix(".py")
    parts = [part for part in stem.split("/") if part]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


# TODO(ruff-gate-requirements-drift): الفرق بين حالتين مش متفرّق هنا:
#   ١. حزمة خارجية مش في المشروع خالص ← بتتخطّى (صح).
#   ٢. حزمة موجودة في requirements-dev.txt ومش متثبتة في الـCI ← بتتخطّى كمان،
#      وده عيب في الرقم مش في الفرع، ولازم يفشل.
# القرار مؤجّل بطلب من صاحب المشروع. لو اتعمل: الفحص بيقرا requirements-dev.txt
# ويقارن — الاسم موجود هناك ⇒ ModuleNotFoundError يبقى فشل مش تخطّي.


def _external_missing_module(stderr: str) -> str | None:
    """اسم موديول ناقص من برّه المشروع، أو None لو النقص في كودنا.

    اعتمادية خارجية مش متثبتة مش عيب في الفرع؛ النقص في موديول من ملفاتنا عيب.
    """
    match = re.search(r"No module named '([^']+)'", stderr)
    if match is None:
        return None
    top = match.group(1).split(".")[0]
    if Path(top + ".py").is_file() or Path(top).is_dir():
        return None
    return top


def _exception_name(stderr: str) -> str:
    """اسم آخر استثناء في التتبّع، للرسالة المختصرة."""
    for line in reversed(stderr.strip().splitlines()):
        match = re.match(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt)):", line.strip())
        if match is not None:
            return match.group(1)
    return "فشل"


def _import_problems(files: list[str]) -> list[tuple[str, str, str]]:
    """(الموديول، نوع الخطأ، سطر مختصر) لكل ملف فشل استيراده."""
    problems: list[tuple[str, str, str]] = []
    for path in files:
        if not path.endswith(".py") or path.startswith(IMPORT_SKIP_PREFIXES):
            continue
        module = _module_name(path)
        if not module:
            continue
        try:
            # noqa: S603 — اسم الموديول جه من مسار في `git diff`، مش مدخل خارجي.
            run = subprocess.run(  # noqa: S603
                [sys.executable, "-c", "import importlib, sys; importlib.import_module(sys.argv[1])", module],
                capture_output=True,
                text=True,
                timeout=IMPORT_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            problems.append((module, "Timeout", f"أكتر من {IMPORT_TIMEOUT_SECONDS} ثانية"))
            continue
        if run.returncode == 0:
            continue
        if _external_missing_module(run.stderr) is not None:
            continue
        tail = [line for line in run.stderr.strip().splitlines() if line.strip()]
        problems.append((module, _exception_name(run.stderr), tail[-1][:160] if tail else ""))
    return problems


def main() -> int:
    _require_base()
    files = _changed_files()
    print(f"ملفات بايثون المتغيّرة: {len(files)}")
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

    print(f"ملفات جديدة: {len(new_files)} | ملفات زادت مخالفاتها: {len(regressions)}")

    failed = False
    if dirty_new:
        failed = True
        for name, codes in dirty_new:
            print(
                f"ملف جديد مش نضيف: {Path(name).name} — {len(codes)} مخالفة ({', '.join(sorted(set(codes)))})"
            )
    if regressions:
        failed = True
        for name, before, after, codes in regressions:
            print(
                f"زادت المخالفات: {Path(name).name} — كان {before}، بقى {after} ({', '.join(sorted(set(codes)))})"
            )
    if failed:
        print("بوابة ruff للمتغيّر: FAIL — صلّح الملف في الفرع. مفيش --fix في الـCI.")
        return 1
    print("بوابة ruff للمتغيّر: PASS")

    imports = _import_problems(files)
    if imports:
        for module, kind, detail in imports:
            shown = detail if detail.startswith(kind) else f"{kind}: {detail}"
            print(f"استيراد فاشل: {module} — {shown}")
        print("فحص الاستيراد: FAIL — الملف بيتفشّل عند الاستيراد (مش عند التشغيل).")
        return 1
    checked = len([f for f in files if f.endswith(".py") and not f.startswith(IMPORT_SKIP_PREFIXES)])
    print(f"فحص الاستيراد: PASS ({checked} موديول)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
