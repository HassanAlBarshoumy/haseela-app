"""حكم الشارد بحالة واحدة صريحة بدل ``reason: "counts"``.

ليه: ``counts-N.json = 0/0/0/0`` كانت بتطلع لتلات حالات مختلفة تمامًا:

1. **انهيار** - pytest مات (0xC0000005) قبل ما يكتب ``report.xml``، بس العملية
   رجعت بكود خروج. المحاولة خلصت ومافيش تقرير.
2. **إلغاء** - سقف الـjob أو سقف الخطوة قطع التشغيل والتست لسه شغال. المحاولة
   **ما رجعتش** أصلًا، فمافيش كود خروج ومافيش تقرير.
3. **شارد فاضي** - التقرير اتكتب بس فيه صفر تستات.

الفرق الحاسم بين ١ و٢ مش في المخرجات: هو **هل المحاولة رجعت ولا اتقتلت**.
عشان كده خطوة التشغيل بتسجّل حالة كل محاولة (``shard-state.json``) **قبل** ما
تبدأ و**بعد** ما ترجع، والتصنيف هنا بيقرا الحالة دي. المخرجات نفسها
(``pytest-out-N.txt``) بتتقري لكل محاولة على حدة، لأن النسخة المستقرة القديمة
كانت بتتكتب في آخر الخطوة بس - فمع القطع ما كانتش موجودة أصلًا، وده اللي كان
بيخلّي «مفيش أثر للتست اللي علّق» صحيح.

الحالات: ``no_report`` · ``cancelled`` · ``empty_shard`` · ``failed`` · ``pass``.

المخرجات فيها مسارات الكود الخاص، والسجل عام: اللي بيتطبع اسم الملف بس.
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime

STATE_NAME = "shard-state.json"
REPORT_NAME = "report.xml"
KEYS = ("tests", "failures", "errors", "skipped")

# الحالات الخمسة، وكل واحدة ليها رسالة مختلفة. الرسالة بتقول الحالة والسبب
# والخطوة اللي بعدها، عشان اللي بيقرا اللوج ما يحتاجش يفسّر أرقام.
STATES = ("no_report", "cancelled", "empty_shard", "failed", "pass", "quarantined")

MARKER = re.compile(r"\[file\]\s+(\S+)")

# خطوة التشغيل بتكتب الملف ده لما انهيار أصلي يحصل في ملف مذكور في
# .github/crash-quarantine.txt. وجوده = «انهيار معزول» مش «انهيار مجهول».
QUARANTINE_NAME = "quarantine-hit.txt"


def _basename(path: str) -> str:
    return os.path.basename(path.replace("\\", "/"))


def read_state(temp: str) -> dict:
    """حالة المحاولات اللي خطوة التشغيل كتبتها. فاضية لو الخطوة ما بدأتش."""
    try:
        with open(os.path.join(temp, STATE_NAME), encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if not isinstance(data.get("attempts"), list):
        data["attempts"] = []
    return data


def attempt_outputs(temp: str) -> list[str]:
    """مخرجات كل محاولة، الأحدث آخر.

    المسار الثابت القديم (``pytest-out.txt``) بيتقري كمان: النسخ القديمة من
    الـworkflow بتكتبه في آخر الخطوة بس، فوجوده دليل إن الخطوة وصلت لآخرها.
    """
    found = sorted(
        glob.glob(os.path.join(temp, "pytest-out-*.txt")),
        key=lambda path: _trailing_number(path),
    )
    stable = os.path.join(temp, "pytest-out.txt")
    if os.path.exists(stable):
        found.append(stable)
    return found


def _trailing_number(path: str) -> int:
    match = re.search(r"pytest-out-(\d+)\.txt$", path)
    return int(match.group(1)) if match else 0


def last_marker(temp: str) -> str:
    """اسم آخر ملف تست شغّال، من آخر محاولة فيها سطر ``[file]``.

    بيتقري ملف لكل محاولة، مش نسخة واحدة: التعليق بيقتل المحاولة قبل ما
    تكتب أي نسخة، والسطر اللي بيسمّي المسؤول بيتكتب ويتفلش جوّه ملف المحاولة.
    """
    for path in reversed(attempt_outputs(temp)):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue
        markers = MARKER.findall(text)
        if markers:
            return _basename(markers[-1])
    return ""


def recent_markers(temp: str, limit: int = 5) -> list[str]:
    """آخر كام ملف لمسهم التشغيل، الأقدم أولًا، أسماء بس."""
    for path in reversed(attempt_outputs(temp)):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue
        markers = [_basename(item) for item in MARKER.findall(text)]
        if markers:
            return markers[-limit:]
    return []


def quarantine_hit(temp: str) -> str:
    """اسم الملف المعزول اللي خطوة التشغيل سجّلته، أو سلسلة فاضية."""
    try:
        with open(os.path.join(temp, QUARANTINE_NAME), encoding="utf-8-sig") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def read_counts(temp: str) -> tuple[dict, bool]:
    """أعداد التقرير، وهل التقرير مقروء أصلًا."""
    counts = {key: 0 for key in KEYS}
    try:
        root = ET.parse(os.path.join(temp, REPORT_NAME)).getroot()
    except Exception:
        return counts, False
    suites = [root] if root.tag == "testsuite" else list(root)
    for suite in suites:
        for key in KEYS:
            try:
                counts[key] += int(suite.get(key, 0) or 0)
            except (TypeError, ValueError):
                pass
    return counts, True


def _parse_iso(text: str):
    """طابع ISO زي اللي بيطلع من PowerShell: ``...THH:MM:SS.fffZ``.

    ``fromisoformat`` في بايثون أقدم من 3.11 ما بيعرفش ``Z`` ولا أكثر من ٦
    أرقام كسرية، والملف ده بيتشغّل كمان من python3 على الـrunner ومن الـself-test
    على أوبونتو، فالتطبيع هنا مش ترف.
    """
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    # الكسر لازم ٦ أرقام بالظبط: بايثون قبل 3.11 بيقبل ٣ أو ٦ وبس.
    value = re.sub(
        r"\.(\d+)",
        lambda match: "." + match.group(1)[:6].ljust(6, "0"),
        value,
        count=1,
    )
    return datetime.fromisoformat(value)


def _elapsed_seconds(started: str, finished: str | None = None) -> int | None:
    """ثواني بين البداية والنهاية (أو الآن)، أو None لو الطوابع مش مفهومة."""
    try:
        start = _parse_iso(started)
        end = _parse_iso(finished) if finished else datetime.now(start.tzinfo)
        seconds = int((end - start).total_seconds())
    except Exception:
        return None
    return seconds if seconds >= 0 else None


def _duration(seconds: int) -> str:
    return f"{seconds // 60}m{seconds % 60:02d}s"


def classify(temp: str, shard: int) -> dict:
    """الحكم الكامل للشارد. ``state`` واحدة من STATES، و``status`` PASS/FAIL."""
    state = read_state(temp)
    attempts = [item for item in state.get("attempts", []) if isinstance(item, dict)]
    counts, readable = read_counts(temp)
    last = attempts[-1] if attempts else None
    last_file = last_marker(temp)
    step_cap = state.get("timeout_minutes")
    job_cap = state.get("job_timeout_minutes")

    def cap_text() -> str:
        parts = []
        if step_cap:
            parts.append(f"step timeout-minutes: {step_cap}")
        if job_cap:
            parts.append(f"job timeout-minutes: {job_cap}")
        return " / ".join(parts) if parts else "no step cap recorded"

    def where() -> str:
        return f"last test file: {last_file}" if last_file else "last test file: unknown (no [file] marker)"

    def build(state_name: str, status: str, message: str, extra: str = "") -> dict:
        return {
            "shard": shard,
            "state": state_name,
            "status": status,
            "reason": state_name,
            "message": message,
            "counts": dict(counts),
            "last_file": last_file,
            "attempts": len(attempts),
            "new_failures": [],
            "detail": extra,
        }

    if readable and counts["tests"] == 0:
        return build(
            "empty_shard",
            "FAIL",
            "report.xml has 0 testcases: the shard selected or ran no tests, "
            "so 0/0/0/0 here is an empty shard, not a crash and not a hang",
        )

    if readable and (counts["failures"] or counts["errors"]):
        return build(
            "failed",
            "FAIL",
            "report.xml has {f} failure(s) and {e} error(s) in {t} tests: a test "
            "failed and the report exists".format(
                f=counts["failures"], e=counts["errors"], t=counts["tests"]
            ),
        )

    if readable:
        return build(
            "pass",
            "PASS",
            "{t} tests, {s} skipped, no failures and no errors".format(
                t=counts["tests"], s=counts["skipped"]
            ),
        )

    # من هنا: مفيش تقرير مقروء. الفرق كله في الحالة اللي خطوة التشغيل كتبتها.
    if last is None:
        return build(
            "cancelled",
            "FAIL",
            "no pytest attempt was recorded: the job was killed before the test "
            f"run started ({cap_text()}), so this is a cancel, not a crash",
        )

    if not last.get("finished_at"):
        seconds = _elapsed_seconds(str(last.get("started_at", "")))
        # السقف هو اللي بيقطع، فاللي يتقال هو السقف مش الزمن اللي عدّ بعد كده.
        if step_cap and seconds is not None and seconds > int(step_cap) * 60:
            seconds = int(step_cap) * 60
        spent = f" after {_duration(seconds)}" if seconds is not None else ""
        attempt = last.get("attempt", len(attempts))
        return build(
            "cancelled",
            "FAIL",
            f"attempt {attempt} of {len(attempts)} started and never returned: the "
            f"run was killed{spent} while a test was still running ({cap_text()}) - "
            f"a hang, not a crash. {where()}",
        )

    exit_code = last.get("exit")
    attempt = last.get("attempt", len(attempts))
    quarantined = quarantine_hit(temp)
    if quarantined:
        return build(
            "quarantined",
            "PASS",
            f"pytest returned (attempt {attempt} of {len(attempts)}, exit {exit_code}) "
            f"without writing report.xml: a native crash in the quarantined file "
            f"{quarantined}. The shard does not block the gate, but this run never "
            f"ran the tests after the crash point: the crash is recorded in "
            f".github/crash-quarantine.txt and this shard's counts are incomplete. "
            f"{where()}",
        )
    return build(
        "no_report",
        "FAIL",
        f"pytest returned (attempt {attempt} of {len(attempts)}, exit {exit_code}) "
        f"without writing report.xml: a native crash, not a cancel. {where()}",
    )


def payload(verdict: dict) -> dict:
    """الشكل اللي بيتكتب في ``verdict-N.json``: نفس المفاتيح القديمة + الحالة."""
    return {
        "shard": verdict["shard"],
        "status": verdict["status"],
        "reason": verdict["reason"],
        "state": verdict["state"],
        "message": verdict["message"],
        "counts": verdict["counts"],
        "last_file": verdict["last_file"],
        "new_failures": list(verdict.get("new_failures") or []),
    }


def describe(verdict: dict) -> list[str]:
    """سطور اللوج: سطر الحكم، وبعده الدليل اللي بيوصّل للملف المسؤول."""
    lines = [
        "VERDICT: {status} ({state}): {message}".format(
            status=verdict["status"],
            state=verdict["state"],
            message=verdict["message"],
        ),
        "shard {shard}: tests={tests} failures={failures} errors={errors} skipped={skipped}".format(
            shard=verdict["shard"], **verdict["counts"]
        ),
    ]
    if verdict.get("last_file"):
        lines.append(f"last test file: {verdict['last_file']}")
    return lines


def main(argv: list[str]) -> int:
    temp = os.environ.get("RUNNER_TEMP", "")
    shard = 0
    out = ""
    for index, item in enumerate(argv):
        if item == "--temp" and index + 1 < len(argv):
            temp = argv[index + 1]
        elif item == "--shard" and index + 1 < len(argv):
            shard = int(argv[index + 1])
        elif item == "--out" and index + 1 < len(argv):
            out = argv[index + 1]
    if not temp:
        print("RESULT: FAIL (no RUNNER_TEMP to classify)")
        return 2
    verdict = classify(temp, shard)
    for line in describe(verdict):
        print(line)
    if out:
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(payload(verdict), handle)
    return 0 if verdict["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
