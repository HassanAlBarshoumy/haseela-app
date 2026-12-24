"""حارس حكم النشر: الحالات اللي لازم ترفض والحالة الوحيدة اللي لازم تعدّي.

بيشتغل بـpython عادي، بلا pytest وبلا حزم: ``python3
.github/scripts/test_suite_verdict.py``. بيتنادى من job ``build-contract`` في
``ci.yml`` على كل دفع، زي حارس الشارد.

الحالة اللي بيدافع عنها: حارس النشر كان بيرفض **كل** بناء لأن
``baseline-integrity`` بيتبقى ``skipped`` مع ``baseline: false``. التصليح
سمح لـ``skipped`` له هو وحده — والتستات هنا بتثبت إن الباب ده ما اتفتحش لغيره،
وإن سويت ناقصة ما بتعدّيش حتى لو كل اللي فيها أخضر.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import suite_verdict  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        FAILURES.append(message)


def suite(baseline: str = "success", shard2: str = "success") -> list[tuple[str, str]]:
    """سويت كاملة زي ما build.yml بينتجها، بمدخلات قابلة للتغيير."""
    return [
        ("resolve", "success"),
        ("suite / ruff-gate", "success"),
        ("suite / build-contract", "success"),
        ("suite / shard (1)", "success"),
        ("suite / shard (2)", shard2),
        ("suite / shard (3)", "success"),
        ("suite / shard (4)", "success"),
        ("suite / baseline-integrity", baseline),
        ("suite / summary", "success"),
        ("build", "success"),
    ]


def verdict(jobs: list[tuple[str, str]]) -> tuple[bool, str]:
    return suite_verdict.evaluate(jobs)


# ١. الحالة اللي وقفت النشر فعلًا: كل حاجة خضرا وbaseline-integrity skipped.
ok, reason = verdict(suite(baseline="skipped"))
check(ok, f"baseline-integrity skipped لازم يعدّي، رفض بـ: {reason}")

# ٢. ولو اشتغل ونجح، بعد ما يعدّي برضه.
ok, reason = verdict(suite(baseline="success"))
check(ok, f"baseline-integrity success لازم يعدّي، رفض بـ: {reason}")

# ٣. ولو اشتغل وفشل، لازم يرفض: skipped مسموح، failure لأ.
ok, reason = verdict(suite(baseline="failure"))
check(not ok, "baseline-integrity failure لازم يرفض")

# ٤. ولو اشتغل واتلغى، برضه لأ.
ok, reason = verdict(suite(baseline="cancelled"))
check(not ok, "baseline-integrity cancelled لازم يرفض")

# ٥. الباب ما اتفتحش لغيره: شارد skipped يرفض.
ok, reason = verdict(suite(shard2="skipped"))
check(not ok, "shard skipped لازم يرفض")

# ٦. ولا شارد فشل.
ok, reason = verdict(suite(shard2="failure"))
check(not ok, "shard failure لازم يرفض")

# ٧. ولا summary متخطّي.
jobs = [(n, c) for n, c in suite() if n != "suite / summary"]
ok, reason = verdict(jobs)
check(not ok, "غياب summary لازم يرفض")

# ٨. ولا سويت ناقصة شارد.
jobs = [(n, c) for n, c in suite() if n != "suite / shard (4)"]
ok, reason = verdict(jobs)
check(not ok, "سويت من غير شارد ٤ لازم ترفض")

# ٩. ولا run من غير سويت خالص.
ok, reason = verdict([("build", "success")])
check(not ok, "run بلا أي job سويت لازم يرفض")

# ١٠. ruff-gate وbuild-contract جزء من الحكم.
for dropped in ("suite / ruff-gate", "suite / build-contract"):
    jobs = [(n, c) for n, c in suite() if n != dropped]
    ok, reason = verdict(jobs)
    check(not ok, f"غياب {dropped} لازم يرفض")

# ١١. قراءة السطور اللي الـworkflow بيبعتها فعلًا (TSV) ما تسيبش أي job بره الحكم.
parsed = suite_verdict.parse(
    "resolve\tsuccess\n"
    "suite / shard (1)\tsuccess\n"
    "suite / shard (2)\tsuccess\n"
    "suite / shard (3)\tsuccess\n"
    "suite / shard (4)\tsuccess\n"
    "suite / ruff-gate\tsuccess\n"
    "suite / build-contract\tsuccess\n"
    "suite / baseline-integrity\tskipped\n"
    "suite / summary\tsuccess\n"
)
check(len(parsed) == 9, f"القراءة ضيّعت صفوف: {len(parsed)}")
ok, reason = verdict(parsed)
check(ok, f"قراءة TSV الحقيقية لازم تعدّي، رفض بـ: {reason}")

if FAILURES:
    for message in FAILURES:
        print(f"FAIL: {message}")
    sys.exit(1)
print("suite_verdict: all checks passed")
