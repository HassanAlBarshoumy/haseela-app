r"""حكم «هل السويت اللي ورا الأرتيفاكت نجح فعلًا؟» قبل أي نشر.

السبب: حارس النشر في ``beta-release.yml`` كان بيعتبر إن **كل** job تحت
``suite /`` لازم يكون ``success``. و``baseline-integrity`` عنده
``if: inputs.baseline``، و``build.yml`` بيمرّر ``baseline: false`` (أخضر مطلق)،
فالـjob بيتبقى ``skipped`` في كل بناء — يعني الحارس كان بيرفض **كل** نشر من
ساعة ما ``baseline`` بقى ``false``. الحارس اللي بيسقط دايمًا أسوأ من مفيش حارس.

القاعدة هنا، وهي ضيقة بقصد:

* ``suite / baseline-integrity`` مسموح له ``skipped`` **أو** ``success``،
  وما يجوزش أي حاجة تانية. هو الوحيد المسموح له، لأن هو الوحيد اللي مشغّل
  بشرط.
* أي job تاني تحت ``suite /`` (الشوارد، ``ruff-gate``، ``build-contract``،
  ``summary``) لازم ``success``.
* الشوارد الأربعة و``ruff-gate`` و``build-contract`` و``summary`` لازم يكونوا
  **موجودين**. غياب واحد منهم معناه إن اللي اتبنى ما عدّاش على السويت الكاملة،
  حتى لو الـrun نفسه أخضر.

المخرجات: سطر واحد بلا أي مسار كود خاص (السجل عام)، وكود خروج 1 عند الرفض.

الاستخدام::

    gh api "repos/O/R/actions/runs/ID/jobs?per_page=100" --paginate \
        --jq '.jobs[] | "\(.name)\t\(.conclusion)"' | python3 suite_verdict.py
"""

from __future__ import annotations

import json
import sys

SUITE_PREFIX = "suite / "
SKIPPABLE = frozenset({SUITE_PREFIX + "baseline-integrity"})
REQUIRED = frozenset(
    {
        *(f"{SUITE_PREFIX}shard ({n})" for n in (1, 2, 3, 4)),
        SUITE_PREFIX + "ruff-gate",
        SUITE_PREFIX + "build-contract",
        SUITE_PREFIX + "summary",
    }
)


def parse(text: str) -> list[tuple[str, str]]:
    """سطور ``name<TAB>conclusion`` (أو JSON list) إلى أزواج."""
    stripped = text.strip()
    if not stripped:
        return []
    if stripped.startswith("["):
        return [(item["name"], item["conclusion"] or "") for item in json.loads(stripped)]
    pairs: list[tuple[str, str]] = []
    for line in stripped.splitlines():
        if not line.strip():
            continue
        name, _, conclusion = line.partition("\t")
        pairs.append((name.strip(), conclusion.strip()))
    return pairs


def evaluate(jobs: list[tuple[str, str]]) -> tuple[bool, str]:
    """(نجح؟، السبب). السبب بيشرح الحالة الأولى اللي رفضت، أو عدّاد النجاح."""
    suite = [(name, conclusion) for name, conclusion in jobs if name.startswith(SUITE_PREFIX)]
    if not suite:
        return False, "no suite job in this run: there is no test result behind these artifacts"

    by_name = dict(suite)
    missing = sorted(name for name in REQUIRED if name not in by_name)
    if missing:
        return False, "the suite is incomplete, missing: " + ", ".join(missing)

    for name, conclusion in sorted(suite):
        allowed = ("success", "skipped") if name in SKIPPABLE else ("success",)
        if conclusion not in allowed:
            return False, f"{name} concluded '{conclusion}', allowed: {'/'.join(allowed)}"

    skipped = sorted(name for name, conclusion in suite if conclusion == "skipped")
    tail = f" (skipped by design: {', '.join(skipped)})" if skipped else ""
    return True, f"{len(suite)} suite jobs green{tail}"


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 else None
    text = open(path, encoding="utf-8").read() if path else sys.stdin.read()
    ok, reason = evaluate(parse(text))
    print(("PASS: " if ok else "FAIL: ") + reason)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
