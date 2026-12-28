"""عقد `.github/workflows/build.yml`: الشروط اللي لو غابت بيطلع أرتيفاكت مكسور.

السبب اللي عمل الملف ده: فيه نسخة تانية من `build.yml` في المستودع الخاص
(`haseela`) مفيهاش `third_party` ولا مسار النشر، وطريقة المزامنة المكتوبة بين
المستودعين هي «انقل تغييرات الـworkflow من الخاص للعام». أي حد بينسخ الملف
كله بيمسح `third_party` و`resolve` و`suite` و`publish_tag` **بصمت**. الحارس ده
بيخلّي النسخ ده يفشل عند الدفع بدل ما يوصل للسوق.

الفحص على طبقتين:

1. **نصّي (دايمًا)**: الأسطر المطلوبة موجودة في الملف بعد إسقاط سطور التعليق
   الكاملة — عشان شرط مكتوب في كومنت ما يعدّيش.
2. **بنيوي (لو PyYAML متاح)**: الاسم والصلاحيات ومدخلات الـdispatch والـjobs،
   و`baseline` في الـsuite، وفلاجز Nuitka **جوّه خطوة البناء نفسها** بعد إسقاط
   تعليقات PowerShell. لو PyYAML مش متاح، الطبقة دي بتتخطى **وبتتكتب** إنها
   اتخطّت — مفيش «تم الفحص» كدب.
"""

from __future__ import annotations

import pathlib
import re
import sys

DEFAULT_PATH = pathlib.Path(".github/workflows/build.yml")

# كل شرط: (وصف قصير, نص لازم يكون موجود)
REQUIRED: tuple[tuple[str, str], ...] = (
    ("حزم مجلد third_party", "--include-data-dir=third_party=third_party"),
    (
        "حزم موديولات access_parser الـ.py",
        "--include-data-files=third_party/access_parser/*.py=third_party/access_parser/",
    ),
    (
        "حزم موديولات construct الـ.py",
        "--include-data-files=third_party/construct/*.py=third_party/construct/",
    ),
    (
        "حزم موديولات construct/lib الـ.py",
        "--include-data-files=third_party/construct/lib/*.py=third_party/construct/lib/",
    ),
    (
        "يشحن سجل النماذج: model_registry بيقراه من مجلد التطبيق وقت التشغيل",
        "--include-data-file=models_manifest.json=models_manifest.json",
    ),
    ("الحارس يطلب إشعار الترخيص في الحزمة", "src/dist/main.dist/third_party/NOTICE"),
    ("حارس مقارنة مجموعات third_party", "third_party is incomplete in the bundle"),
    ("حارس استيراد موديولات third_party", "Prove the bundled third_party modules import"),
    (
        "الحارس النهائي على الناتج المبني (بيمسك أي ملف الكود بيقراه ومش في الحزمة)",
        "check_bundle_complete.py",
    ),
    (
        "قالب الترجمة بيتولّد أوتوماتيك في البناء",
        "python scripts/update_translation_template.py",
    ),
    (
        "البناء بيفشل لو نص لسه ناقص بعد التوليد",
        "missing from locales/haseela.pot after automatic extraction",
    ),
    (
        "فحص الترجمة بعد التوليد بيقيس الشجرة نفسها",
        "python scripts/translation_report.py --json",
    ),
    ("مسار النشر موجود", "publish_tag"),
    ("صلاحية الكتابة للنشر", "contents: write"),
    ("الفحص بيتنادى كـjob مطلوب قبل البناء", "uses: ./.github/workflows/ci-sharded.yml"),
    ("البناء والفحص على نفس الـSHA", "needs.resolve.outputs.sha"),
    ("البناء يطلب أخضر مطلق", "baseline: false"),
)

NAME = "Build Haseela installer"


def strip_full_line_comments(text: str) -> str:
    """يسقط سطور التعليق الكاملة، عشان شرط مكتوب في كومنت ما يعدّيش."""
    kept = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    return "\n".join(kept)


def strip_powershell_comments(text: str) -> str:
    """يسقط تعليقات PowerShell من نص خطوة واحدة (من `#` لآخر السطر)."""
    return re.sub(r"#[^\n]*", "", text)


def text_checks(path: pathlib.Path) -> list[str]:
    raw = path.read_text(encoding="utf-8")
    body = strip_full_line_comments(raw)
    missing = [description for description, marker in REQUIRED if marker not in body]
    if f"name: {NAME}" not in body:
        missing.append(f"اسم الـworkflow مش «{NAME}» (نسخة غريبة اتحطت مكانه؟)")
    return missing


def structural_checks(path: pathlib.Path) -> list[str]:
    """فحص بنيوي بـYAML. بيرجّع قائمة المشاكل، أو ['__skipped__'] لو PyYAML مش متاح."""
    try:
        import yaml  # type: ignore[import-untyped]
    except Exception:
        return ["__skipped__"]

    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as error:  # noqa: BLE001 - أي خطأ YAML معناه ملف مكسور
        return [f"الملف مش YAML صالح: {error}"]

    if not isinstance(document, dict):
        return ["الملف مش mapping YAML صالح"]

    problems: list[str] = []
    if document.get("name") != NAME:
        problems.append(f"name لازم يكون «{NAME}»")

    permissions = document.get("permissions")
    contents = permissions.get("contents") if isinstance(permissions, dict) else None
    if contents != "write":
        problems.append("permissions.contents لازم تكون write (النشر محتاجها)")

    # PyYAML بيحوّل المفتاح `on` لبوليان True، فبندوّر على الاتنين.
    triggers = document.get("on", document.get(True))
    dispatch = triggers.get("workflow_dispatch") if isinstance(triggers, dict) else None
    inputs = dispatch.get("inputs") if isinstance(dispatch, dict) else None
    if not isinstance(inputs, dict) or "publish_tag" not in inputs:
        problems.append("workflow_dispatch.inputs لازم تحتوي publish_tag")

    jobs = document.get("jobs")
    if not isinstance(jobs, dict):
        return problems + ["مفيش jobs"]

    for required_job in ("resolve", "suite", "build"):
        if required_job not in jobs:
            problems.append(f"الـjob «{required_job}» مش موجود")

    suite = jobs.get("suite")
    if isinstance(suite, dict):
        uses = str(suite.get("uses", ""))
        if not uses.endswith("ci-sharded.yml"):
            problems.append("الـjob «suite» لازم ينادي ci-sharded.yml")
        with_block = suite.get("with")
        baseline = with_block.get("baseline") if isinstance(with_block, dict) else None
        if baseline is not False:
            problems.append("suite.with.baseline لازم تكون false (أخضر مطلق)")

    build = jobs.get("build")
    if isinstance(build, dict):
        needs = build.get("needs")
        needs_list = needs if isinstance(needs, list) else [needs]
        for required_need in ("resolve", "suite"):
            if required_need not in needs_list:
                problems.append(f"الـjob «build» لازم يعتمد على «{required_need}»")

    # فلاجز Nuitka جوّه خطوة البناء نفسها، مش أي مكان في الملف.
    nuitka_run = ""
    verify_run = ""
    for step in (build or {}).get("steps", []) or []:
        if not isinstance(step, dict):
            continue
        run = str(step.get("run", ""))
        if "python -m nuitka" in run:
            nuitka_run += strip_powershell_comments(run)
        if "Verify build output" in str(step.get("name", "")):
            verify_run += strip_powershell_comments(run)
    if not nuitka_run:
        problems.append("مفيش خطوة فيها أمر Nuitka داخل الـjob «build»")
    else:
        for _, marker in REQUIRED[:4]:
            if marker not in nuitka_run:
                problems.append(f"الفلاج «{marker}» مش جوّه أمر Nuitka")
    if not verify_run:
        problems.append("مفيش خطوة اسمها «Verify build output»")
    elif "src/dist/main.dist/third_party/NOTICE" not in verify_run:
        problems.append("خطوة «Verify build output» مش بتطلب third_party/NOTICE")

    # ترتيب الحارس النهائي: لازم يفحص الناتج المبني قبل ما يتحوّل لـzip، وإلا
    # الحزمة المكسورة تبقى هي اللي تتنشر. الوجود بلا ترتيب مش حماية.
    step_names = [
        str(step.get("name", ""))
        for step in (build or {}).get("steps", []) or []
        if isinstance(step, dict)
    ]
    bundle_index = next(
        (i for i, name in enumerate(step_names) if name == "Check the bundle is complete"), None
    )
    zip_index = next(
        (i for i, name in enumerate(step_names) if name == "Zip portable distribution folder"), None
    )
    if bundle_index is None:
        problems.append("مفيش خطوة اسمها «Check the bundle is complete» جوه الـjob «build»")
    if zip_index is None:
        problems.append("مفيش خطوة اسمها «Zip portable distribution folder» جوه الـjob «build»")
    if bundle_index is not None and zip_index is not None and bundle_index > zip_index:
        problems.append(
            "«Check the bundle is complete» لازم تيجي قبل «Zip portable distribution folder»"
        )

    return problems


def main(argv: list[str]) -> int:
    path = pathlib.Path(argv[1]) if len(argv) > 1 else DEFAULT_PATH
    if not path.exists():
        print(f"FAIL: ملف الـworkflow مش موجود: {path}")
        return 1

    missing = text_checks(path)
    structural = structural_checks(path)
    skipped = structural == ["__skipped__"]
    if skipped:
        structural = []

    if missing or structural:
        print(f"FAIL: عقد {path} مكسور — نصي: {len(missing)} · بنيوي: {len(structural)}")
        for description in missing:
            print(f"  - [نصي] {description}")
        for problem in structural:
            print(f"  - [بنيوي] {problem}")
        print(
            "أشهر سبب: نسخة build.yml من المستودع الخاص (haseela) اتحطت فوق نسخة "
            "المستودع العام. البناء والنشر بيحصلوا في العام فقط."
        )
        return 1

    print(f"PASS: عقد {path} سليم — {len(REQUIRED) + 1} شرط نصي.")
    if skipped:
        print(
            "تعذّر الفحص البنيوي: PyYAML مش متاح في البيئة دي — "
            "الفحص النصي هو اللي اتعمل، والفحص البنيوي ما اتعملش."
        )
    else:
        print("PASS: الفحص البنيوي اتعمل كمان (YAML).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
