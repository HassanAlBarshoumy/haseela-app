#!/usr/bin/env python3
"""قائمة ملفات الحزمة في build.yml لازم تطابق المستودع الخاص قبل البناء.

ليه: ``$required`` في ``build.yml`` بتتفحص بعد ٢٥ دقيقة بناء. لما دمج إزالة
الواجهة الإنجليزية شال ``resources/help_en.html`` و``locales/en/...``، القائمة
فضلت بتطلبهم، والبناء سقط بعد نص ساعة شغل. الفحص هنا بيقرا نفس القائمة من
``build.yml`` وبيتأكد إن كل سطر ليها إما ملف موجود في المستودع الخاص، أو
مسجّل في ``GENERATED`` بسبب مكتوب ليه.

الحكم:
- سطر في القائمة ومش في المستودع ومش مسجّل ⇒ فشل (ده اللي حصل مع help_en).
- سطر مسجّل في ``GENERATED`` ومش في القائمة ⇒ فشل (قايمة بايتة، تتشال).
- سطر مسجّل في ``GENERATED`` وموجود في المستودع ⇒ فشل (يبقى ملف مستودع،
  ويتشال من ``GENERATED`` عشان الفحص يبقى بيفحصه فعلًا).

الاستخدام (من جذر المستودع العام، والمستودع الخاص في ``src/``)::

    python .github/scripts/check_bundle_manifest.py
"""

from __future__ import annotations

import pathlib
import re
import sys

BUILD_YML = pathlib.Path(".github/workflows/build.yml")
PRIVATE_ROOT = pathlib.Path("src")
PREFIX = "src/dist/main.dist/"

# مسارات بتتولّد أثناء البناء، مش ملفات في المستودع. السبب مكتوب لكل واحد،
# وأي مسار هنا بيتأكد إنه لسه في القائمة وإنه مش موجود في المستودع.
GENERATED: dict[str, str] = {
    "haseela.exe": "Nuitka — خطوة Build standalone EXE",
    "resources/changelog.json": "خطوة Generate release notes and changelog snapshot",
    "sherpa_onnx": "حزمة بايثون بتتحزم مع Nuitka",
}


def required_entries(text: str) -> list[str]:
    """أسطر مصفوفة ``$required`` من نص الـworkflow، بترتيبها."""
    start = text.find("$required = @(")
    if start == -1:
        raise SystemExit("FAIL: مش لاقي $required في build.yml — الفحص نفسه محتاج تحديث")
    end = text.find(")", start)
    if end == -1:
        raise SystemExit("FAIL: $required مفتوحة ومش مقفولة في build.yml")
    block = text[start:end]
    entries: list[str] = []
    for raw in block.splitlines():
        match = re.search(r'"([^"]+)"', raw)
        if match:
            entries.append(match.group(1))
    if not entries:
        raise SystemExit("FAIL: $required فاضية — القائمة دي هي الفحص كله")
    return entries


def main() -> int:
    if not BUILD_YML.exists():
        print(f"FAIL: مش لاقي {BUILD_YML}")
        return 1
    if not PRIVATE_ROOT.is_dir():
        print(f"FAIL: مش لاقي المستودع الخاص في {PRIVATE_ROOT}")
        return 1
    entries = required_entries(BUILD_YML.read_text(encoding="utf-8"))
    problems: list[str] = []
    checked = 0
    generated = 0
    seen_generated: set[str] = set()
    for entry in entries:
        if not entry.startswith(PREFIX):
            problems.append(f"{entry}: مش تحت {PREFIX} — الفحص مش عارف يطابقها")
            continue
        rel = entry[len(PREFIX) :]
        if rel in GENERATED:
            seen_generated.add(rel)
            generated += 1
            if (PRIVATE_ROOT / rel).exists():
                problems.append(
                    f"{rel}: مسجّل إنه بيتولّد في البناء، لكنه موجود في المستودع — "
                    "شيله من GENERATED عشان الفحص يبقى بيفحصه"
                )
            continue
        checked += 1
        if not (PRIVATE_ROOT / rel).exists():
            problems.append(
                f"{rel}: مطلوب في الحزمة ومش موجود في المستودع — يا إما الملف "
                "اتشال والقائمة لازم تتحدّث، يا إما مساره غلط"
            )
    for rel, why in GENERATED.items():
        if rel not in seen_generated:
            problems.append(f"{rel}: مسجّل في GENERATED ({why}) ومش في $required — شيله")
    if problems:
        print("FAIL: قائمة ملفات الحزمة مش مطابقة للمستودع:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(
        f"PASS: $required مطابقة للمستودع — {checked} ملف موجود، "
        f"{generated} بيتولّد في البناء، صفر تعارض"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
