"""حارس التصنيف: الحالات الثلاث اللي كانت بتطلع ``0/0/0/0`` ما يتلخبطوش تاني.

بيشتغل بـpython عادي، بلا pytest وبلا أي حزمة: ``python3
.github/scripts/test_shard_verdict.py``. بيتنادى من job ``build-contract`` في
``ci.yml`` على كل دفع، قبل أي صرف دقائق رانر.

الحالة اللي بيدافع عنها: قبل كده ``counts-N.json = 0/0/0/0`` و``reason:
"counts"`` كانوا بيطلعوا لانهيار، ولإلغاء، ولشارد فاضي. اتنين منهم اتعالجوا
غلط فعلًا (بند «انهيار شارد ٢» اتقفل على إنه إلغاء). فأي تعديل بيخلّي
اتنين منهم يتفقوا في الحكم بيسقط هنا.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import shard_verdict  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        FAILURES.append(message)


def write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_report(temp: str, tests: int, failures: int = 0, errors: int = 0) -> None:
    suite = ET.Element(
        "testsuite",
        {
            "name": "pytest",
            "tests": str(tests),
            "failures": str(failures),
            "errors": str(errors),
            "skipped": "0",
        },
    )
    ET.ElementTree(suite).write(os.path.join(temp, "report.xml"), encoding="utf-8")


def attempt(number: int, finished: bool, exit_code: int | None = None) -> dict:
    entry = {
        "attempt": number,
        "started_at": "2026-12-23T01:10:00+00:00",
        "timeout_minutes": 20,
    }
    if finished:
        entry["finished_at"] = "2026-12-23T01:13:00+00:00"
        entry["exit"] = exit_code
    return entry


def state(temp: str, attempts: list[dict], step_cap: int | None = 20) -> None:
    payload = {"shard": 1, "job_timeout_minutes": 45, "attempts": attempts}
    if step_cap is not None:
        payload["timeout_minutes"] = step_cap
    write(os.path.join(temp, "shard-state.json"), json.dumps(payload))


def out(temp: str, number: int, files: list[str], extra: str = "") -> None:
    lines = [f"[file] {name}" for name in files]
    if extra:
        lines.append(extra)
    write(os.path.join(temp, f"pytest-out-{number}.txt"), "\n".join(lines) + "\n")


def fixture(name: str) -> str:
    temp = tempfile.mkdtemp(prefix=f"shard-{name}-")
    if name == "crash":
        # انهيار أصلي: العملية رجعت بكود خروج، والتقرير ما اتكتبش، والمحاولتين
        # الاتنين نفس الحكاية.
        state(temp, [attempt(1, True, 3221225477), attempt(2, True, 3221225477)])
        out(temp, 1, ["tests/test_a.py", "tests/test_crashy.py"])
        out(temp, 2, ["tests/test_a.py", "tests/test_crashy.py"],
            "Windows fatal exception: access violation")
    elif name == "cancelled":
        # تعليق: المحاولة بدأت وما رجعتش، والسقف قطعها.
        state(temp, [attempt(1, True, 1), attempt(2, False)])
        out(temp, 1, ["tests/test_a.py"])
        out(temp, 2, ["tests/test_a.py", "tests/test_hangs.py"])
    elif name == "killed_before_start":
        # الـjob اتقتل قبل خطوة التشغيل أصلًا: مفيش حالة ولا تقرير.
        out(temp, 1, [])
    elif name == "empty_shard":
        state(temp, [attempt(1, True, 0)])
        write_report(temp, tests=0)
        out(temp, 1, [])
    elif name == "failed":
        state(temp, [attempt(1, True, 1)])
        write_report(temp, tests=2174, failures=3)
        out(temp, 1, ["tests/test_a.py"])
    elif name == "pass":
        state(temp, [attempt(1, True, 0)])
        write_report(temp, tests=2174)
        out(temp, 1, ["tests/test_a.py"])
    elif name == "quarantined":
        # انهيار أصلي في ملف مذكور في .github/crash-quarantine.txt: خطوة
        # التشغيل كتبت quarantine-hit.txt، فالحكم quarantined مش no_report.
        state(temp, [attempt(1, True, 3221225477), attempt(2, True, 3221225477)])
        out(temp, 1, ["tests/test_a.py", "tests/test_crashy.py"])
        out(temp, 2, ["tests/test_a.py", "tests/test_crashy.py"],
            "Windows fatal exception: access violation")
        write(os.path.join(temp, "quarantine-hit.txt"), "test_crashy.py\n")
    elif name == "no_state_but_report":
        # نسخة قديمة من الـworkflow بلا shard-state.json: التقرير لوحده يكفي.
        write_report(temp, tests=10, failures=1)
    else:  # pragma: no cover
        raise AssertionError(name)
    return temp


REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STEP_HEAD = "      - name: Run tests"


def step_body(path: str, name: str) -> str:
    """نص خطوة واحدة من الـworkflow، من عنوانها لأول خطوة بعدها."""
    with open(path, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    start = next(
        (index for index, line in enumerate(lines) if line.strip() == f"- name: {name}"), None
    )
    if start is None:
        return ""
    body = [lines[start]]
    for line in lines[start + 1:]:
        if line.startswith("      - name:") or (line and not line.startswith(" ")):
            break
        body.append(line)
    return "\n".join(body)


def cap_problems() -> list[str]:
    """سقف الخطوة أقل من ٤٥، والقيمة في الحالة مطابقة للـworkflow."""
    problems = []
    sharded = os.path.join(REPO, ".github", "workflows", "ci-sharded.yml")
    body = step_body(sharded, "Run tests (names of failures only)")
    if not body:
        return ["the shard's Run tests step is missing"]
    import re

    step_cap = re.search(r"timeout-minutes:\s*(\d+)", body)
    state_cap = re.search(r"timeout_minutes\s*=\s*(\d+)", body)
    job_cap = re.search(r"job_timeout_minutes\s*=\s*(\d+)", body)
    if not step_cap:
        problems.append("the shard's Run tests step has no timeout-minutes")
    if not state_cap:
        problems.append("the shard's run script records no timeout_minutes in shard-state.json")
    if not job_cap:
        problems.append("the shard's run script records no job_timeout_minutes")
    if step_cap and int(step_cap.group(1)) >= 45:
        problems.append(
            f"the step cap is {step_cap.group(1)}: a hang would still cost the 45-minute job cap"
        )
    if step_cap and state_cap and step_cap.group(1) != state_cap.group(1):
        problems.append(
            "the step cap and the timeout_minutes recorded in shard-state.json disagree "
            f"({step_cap.group(1)} vs {state_cap.group(1)}): the verdict would quote a wrong number"
        )
    if job_cap and step_cap and int(step_cap.group(1)) >= int(job_cap.group(1)):
        problems.append("the step cap is not below the job cap")

    single = os.path.join(REPO, ".github", "workflows", "ci.yml")
    body = step_body(single, "Run tests (output withheld)")
    if not body:
        problems.append("ci.yml's Run tests step is missing")
    else:
        cap = re.search(r"timeout-minutes:\s*(\d+)", body)
        if not cap:
            problems.append("ci.yml's Run tests step has no timeout-minutes")
        elif int(cap.group(1)) >= 45:
            problems.append(f"ci.yml's step cap is {cap.group(1)}: a hang still costs 45 minutes")
    return problems


def quarantine_problems() -> list[str]:
    """العزل: ملف واحد في القائمة، وانهيار ملف تاني لسه بيفشّل الشارد.

    الفحص نصي على الـworkflow لأن الحكم في shard_verdict بياخد quarantine-hit.txt
    كمسلّمة: اللي بيقرر إن الانهيار يستاهل عزل هو خطوة PowerShell، فلازم
    تتأكد إن شرط المطابقة والـexit 1 التاني لسه موجودين.
    """
    problems = []
    sharded = os.path.join(REPO, ".github", "workflows", "ci-sharded.yml")
    with open(sharded, encoding="utf-8") as handle:
        text = handle.read()

    # القائمة نفسها: ملف واحد بس، واسم ملف مش مسار.
    listing = os.path.join(REPO, ".github", "crash-quarantine.txt")
    if not os.path.exists(listing):
        return ["the crash quarantine list is missing"]
    entries = [
        line.strip()
        for line in open(listing, encoding="utf-8")
        if line.strip() and not line.strip().startswith("#")
    ]
    if len(entries) != 1:
        problems.append(
            f"the crash quarantine list holds {len(entries)} entries, expected 1: "
            "every extra line is a test that never runs on the gate"
        )
    for entry in entries:
        if "/" in entry or "\\" in entry or not entry.endswith(".py"):
            problems.append(f"the quarantine entry {entry!r} must be a bare .py file name")

    body = step_body(sharded, "Run tests (names of failures only)")
    if not body:
        return problems + ["the shard's Run tests step is missing"]
    if "$names -contains $lastName" not in body:
        problems.append("the crash step no longer matches the last file against the list")
    if "$lastName -and" not in body:
        problems.append(
            "the crash step no longer requires a known last file: an unnamed crash would "
            "read as quarantined"
        )
    quarantine_at = body.find("if ($quarantined)")
    exit_after = body.find("exit 1", quarantine_at)
    if quarantine_at < 0:
        problems.append("the crash step has no quarantined branch")
    elif exit_after < 0:
        problems.append(
            "a crash that is not quarantined no longer fails the shard: exit 1 is gone"
        )
    if "quarantine-hit.txt" not in body:
        problems.append("the crash step no longer records quarantine-hit.txt")

    # الملخص: أرضية النص بتحتاج شارد معزول واحد على الأكثر.
    if "len(quarantined_shards) <= 1" not in text:
        problems.append(
            "the summary tolerates more than one quarantined shard: a systemic crash would "
            "read as a clean run"
        )
    return problems


def main() -> int:
    temps = {name: fixture(name) for name in (
        "crash",
        "cancelled",
        "killed_before_start",
        "empty_shard",
        "failed",
        "pass",
        "no_state_but_report",
        "quarantined",
    )}
    verdicts = {name: shard_verdict.classify(temp, 1) for name, temp in temps.items()}

    # ١) الحالة اللي كانت كلها «counts» بقى لكل واحدة اسمها.
    check(verdicts["crash"]["state"] == "no_report", "crash must be no_report")
    check(verdicts["cancelled"]["state"] == "cancelled", "hang must be cancelled")
    check(verdicts["empty_shard"]["state"] == "empty_shard", "empty report must be empty_shard")
    check(verdicts["failed"]["state"] == "failed", "failures must be failed")
    check(verdicts["pass"]["state"] == "pass", "clean report must be pass")

    # ٢) الحارس الحقيقي: التلاتة اللي كانوا بيتلخبطوا ما يتفقوش في الحكم ولا
    # في الرسالة. لو اتحدوا، الاختبار بيسقط قبل الدفع.
    zero = ["crash", "cancelled", "empty_shard"]
    states = [verdicts[name]["state"] for name in zero]
    check(len(set(states)) == 3, f"the three 0/0/0/0 states collapsed: {states}")
    messages = [verdicts[name]["message"] for name in zero]
    check(len(set(messages)) == 3, f"the three 0/0/0/0 messages are not distinct: {messages}")
    check(
        all(verdicts[name]["counts"]["tests"] == 0 for name in zero),
        "the three fixtures must all look like 0/0/0/0 counts",
    )

    # ٣) الرسالة بتحمل اسم الحالة، والـsummary بيقرا الاسم ده مش «counts».
    for name in zero:
        check(
            verdicts[name]["reason"] == verdicts[name]["state"],
            f"{name}: reason must be the state name, not a bucket",
        )
        check(
            "counts" not in verdicts[name]["message"],
            f"{name}: the message must describe the state, not say counts",
        )

    # ٤) القطع قبل ما pytest يبدأ حالة مختلفة عن القطع وهو شغال، ومش انهيار.
    check(verdicts["killed_before_start"]["state"] == "cancelled",
          "a job killed before pytest started must be cancelled")
    check(
        verdicts["killed_before_start"]["message"] != verdicts["cancelled"]["message"],
        "killed-before-start and killed-mid-run must not share a message",
    )

    # ٥) آخر سطر [file] بيوصل من ملف المحاولة نفسها، حتى لو الخطوة اتقتلت
    # قبل ما تكتب النسخة المستقرة.
    check(
        verdicts["cancelled"]["last_file"] == "test_hangs.py",
        f"the hanging test file must be named, got {verdicts['cancelled']['last_file']!r}",
    )
    check(
        verdicts["crash"]["last_file"] == "test_crashy.py",
        f"the crashing test file must be named, got {verdicts['crash']['last_file']!r}",
    )
    check(
        verdicts["empty_shard"]["last_file"] == "",
        "an empty shard has no marker to name",
    )

    # ٦) التقرير من غير حالة (نسخة قديمة من الـworkflow) لسه بيتقرا.
    check(verdicts["no_state_but_report"]["state"] == "failed",
          "a readable report must be classified even without a state file")

    # ٧) الحالة المكتوبة في verdict-N.json فيها الاسم، والمفاتيح القديمة باقية.
    body = shard_verdict.payload(verdicts["cancelled"])
    for key in ("shard", "status", "reason", "state", "message", "new_failures"):
        check(key in body, f"verdict payload lost the {key} key")
    check(body["status"] == "FAIL" and body["reason"] == "cancelled",
          "verdict payload must carry FAIL/cancelled")

    # ٨) كل حالة بتطلع حكمًا مختلفًا في اللوج نفسه.
    lines = {name: shard_verdict.describe(verdict)[0] for name, verdict in verdicts.items()}
    check(len(set(lines[name] for name in zero)) == 3,
          "the printed VERDICT line must differ across the three states")

    # ٩) طابع PowerShell بيتفهم، والمدة بتتحسب منه.
    check(
        shard_verdict._elapsed_seconds(
            "2026-12-23T02:10:00.123Z", "2026-12-23T02:30:00.456Z"
        ) == 1200,
        "the timestamp format the workflow writes must parse into a duration",
    )

    # ١٠) سقف خطوة التشغيل: أقل من سقف الـjob، والقيمة اللي السكربت بيسجّلها في
    # الحالة هي نفسها اللي في الـworkflow - وإلا الرسالة بتقول رقم مش حقيقي.
    for problem in cap_problems():
        FAILURES.append(problem)

    # ١١) العزل: انهيار في ملف في القائمة بيعدّي بحالة quarantined، والملف
    # بيتقال في الرسالة. وانحداره إن حد يشيل الشرط فيرجع no_report.
    check(verdicts["quarantined"]["state"] == "quarantined",
          "a crash in a quarantined file must be quarantined")
    check(verdicts["quarantined"]["status"] == "PASS",
          "a quarantined shard must not block the gate")
    check("test_crashy.py" in verdicts["quarantined"]["message"],
          "the quarantined message must name the file")
    check(verdicts["quarantined"]["reason"] == "quarantined",
          "a quarantined verdict must keep its own reason")
    check(verdicts["crash"]["state"] == "no_report",
          "the same crash without the quarantine marker must stay a failure")
    for problem in quarantine_problems():
        FAILURES.append(problem)

    for temp in temps.values():
        shutil.rmtree(temp, ignore_errors=True)

    for name, verdict in verdicts.items():
        print(f"{name:22s} -> {verdict['status']:4s} {verdict['state']:12s} {verdict['message'][:96]}")
    if FAILURES:
        print("\nRESULT: FAIL")
        for item in FAILURES:
            print(f"  - {item}")
        return 1
    print(f"\nRESULT: PASS ({len(verdicts)} fixtures, the three 0/0/0/0 states stay apart)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
