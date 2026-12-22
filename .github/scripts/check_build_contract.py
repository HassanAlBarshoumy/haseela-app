"""عقد `.github/workflows/build.yml`: الشروط اللي لو غابت بيطلع أرتيفاكت مكسور.

السبب اللي عمل الملف ده: فيه نسخة تانية من `build.yml` في المستودع الخاص
(`haseela`) مفيهاش `third_party` ولا مسار النشر، وطريقة المزامنة المكتوبة بين
المستودعين هي «انقل تغييرات الـworkflow من الخاص للعام». أي حد بينسخ الملف
كله بيمسح `third_party` و`resolve` و`suite` و`publish_tag` **بصمت**. الحارس ده
بيخلّي النسخ ده يفشل في البوابة بدل ما يوصل للسوق.

بيتقرا كنص، مش كـYAML، لأن اللي بيهمنا وجود الأسطر نفسها اللي Nuitka بيتنادى
بها والحارس اللي بيتأكد منها — مش بنية الـworkflow.
"""

from __future__ import annotations

import pathlib
import sys

DEFAULT_PATH = pathlib.Path(".github/workflows/build.yml")

# كل شرط: (وصف قصير, نص لازم يكون موجود)
REQUIRED: tuple[tuple[str, str], ...] = (
    (
        "حزم مجلد third_party",
        "--include-data-dir=third_party=third_party",
    ),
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
        "الحارس يطلب إشعار الترخيص في الحزمة",
        "src/dist/main.dist/third_party/NOTICE",
    ),
    (
        "حارس مقارنة مجموعات third_party",
        "third_party is incomplete in the bundle",
    ),
    (
        "حارس استيراد موديولات third_party",
        "Prove the bundled third_party modules import",
    ),
    (
        "مسار النشر موجود",
        "publish_tag",
    ),
    (
        "صلاحية الكتابة للنشر",
        "contents: write",
    ),
    (
        "الفحص بيتنادى كـjob مطلوب قبل البناء",
        "uses: ./.github/workflows/ci-sharded.yml",
    ),
    (
        "البناء والفحص على نفس الـSHA",
        "needs.resolve.outputs.sha",
    ),
    (
        "البناء يطلب أخضر مطلق",
        "baseline: false",
    ),
)

NAME = "Build Haseela installer"


def check(path: pathlib.Path) -> list[str]:
    """يرجّع أوصاف الشروط الغايبة. قائمة فاضية معناها العقد سليم."""
    if not path.exists():
        return [f"ملف الـworkflow مش موجود: {path}"]
    text = path.read_text(encoding="utf-8")
    missing = [description for description, marker in REQUIRED if marker not in text]
    if f"name: {NAME}" not in text:
        missing.append(f"اسم الـworkflow مش «{NAME}» (نسخة غريبة اتحطت مكانه؟)")
    return missing


def main(argv: list[str]) -> int:
    path = pathlib.Path(argv[1]) if len(argv) > 1 else DEFAULT_PATH
    missing = check(path)
    if missing:
        print(f"FAIL: عقد {path} مكسور — {len(missing)} شرط غايب من {len(REQUIRED) + 1}:")
        for description in missing:
            print(f"  - {description}")
        print(
            "أشهر سبب: نسخة build.yml من المستودع الخاص (haseela) اتحطت فوق نسخة "
            "المستودع العام. البناء والنشر بيحصلوا في العام فقط."
        )
        return 1
    print(f"PASS: عقد {path} سليم — {len(REQUIRED)} شرط كلهم موجودين.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
