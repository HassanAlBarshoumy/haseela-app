"""تستات حارس الاكتمال: الحارس اللي ما بيفشلش على مدخل غلط أعمى بصمت.

بيشتغل بـpython عادي، بلا pytest وبلا أي حزمة: ``python3
.github/scripts/test_check_bundle_complete.py``. بيتنادى من job
``build-contract`` في ``ci.yml`` و``premerge.yml`` على كل دفع/PR.

كل حالة هنا بتبني شجرة مصدر وهمية ومجلد توزيع وهمي، وتتأكد إن الحارس بيقول
«ناقص» لما ينقص ملف، و«سليم» لما يكون كامل. والاختبار الأخير بيشغّل الاستخراج
على كود التطبيق الحقيقي (لو موجود) عشان يتأكد إن المسح نفسه لسه شايف حاجة.
"""

from __future__ import annotations

import os
import shutil
import struct
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_bundle_complete as guard  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        FAILURES.append(message)


def write(path: str, text: str = "") -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def fake_pe(import_name: str) -> bytes:
    """أصغر ملف PE32+ فيه جدول استيراد باسم DLL واحد.

    بنستخدمه عشان نتأكد إن فحص التبعيات بيقرا الـPE فعلًا، مش بيدوّر على نص.
    """
    section_rva = 0x1000
    raw_offset = 0x200
    descriptor_rva = section_rva
    name_rva = section_rva + 0x40
    body = bytearray(0x400)
    struct.pack_into("<IIII", body, 0, 0, 0, 0, name_rva)  # descriptor: Name RVA
    encoded = import_name.encode("latin-1") + b"\0"
    body[0x40 : 0x40 + len(encoded)] = encoded

    pe_offset = 0x40
    optional_size = 240
    header = bytearray(pe_offset)
    header[0:2] = b"MZ"
    struct.pack_into("<I", header, 0x3C, pe_offset)
    pe = bytearray()
    pe += b"PE\0\0"
    pe += struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, optional_size, 0x22)
    optional = bytearray(optional_size)
    struct.pack_into("<H", optional, 0, 0x20B)  # PE32+
    struct.pack_into("<I", optional, 108, 16)  # NumberOfRvaAndSizes
    struct.pack_into("<II", optional, 112 + 8, descriptor_rva, 40)  # import directory
    pe += optional
    section = bytearray(40)
    section[0:8] = b".rdata\0\0"
    struct.pack_into("<IIII", section, 8, 0x400, section_rva, 0x400, raw_offset)
    pe += section
    header[pe_offset : pe_offset + len(pe)] = pe
    padding = b"\0" * (raw_offset - len(header))
    return bytes(header) + padding + bytes(body)


def scenario(source_files: dict[str, str], dist_files: dict[str, str]) -> tuple[str, str]:
    """تبني شجرة مصدر ومجلد توزيع مؤقتين وترجع مساريهم."""
    root = tempfile.mkdtemp(prefix="guard-src-")
    dist = tempfile.mkdtemp(prefix="guard-dist-")
    for name, text in source_files.items():
        write(os.path.join(root, name), text)
    for name, text in dist_files.items():
        write(os.path.join(dist, name), text)
    return root, dist


SOURCE_WITH_JOIN = (
    "import os\n"
    "HERE = os.path.dirname(os.path.abspath(__file__))\n"
    "RES = os.path.join(HERE, 'resources')\n"
    "def load():\n"
    "    return open(os.path.join(RES, 'bank.json'), encoding='utf-8').read()\n"
)

SOURCE_WITH_NAME = "from pathlib import Path\nMANIFEST = Path(__file__).with_name('models_manifest.json')\n"


def case_missing_data_file() -> None:
    root, dist = scenario(
        {"main.py": "", "loader.py": SOURCE_WITH_JOIN, "resources/bank.json": "{}"},
        {"haseela.exe": ""},
    )
    try:
        expected = guard.expected_paths(__import__("pathlib").Path(root))
        check("resources/bank.json" in expected, "الاستخراج ما لاقاش resources/bank.json من os.path.join")
        problems = guard.check_expected_present(expected, __import__("pathlib").Path(dist))
        check(any("resources/bank.json" in item for item in problems), "ملف بيانات ناقص عدّى بلا فشل")
        write(os.path.join(dist, "resources", "bank.json"), "{}")
        for generated in guard.GENERATED_FILES:
            write(os.path.join(dist, generated), "x")
        problems = guard.check_expected_present(expected, __import__("pathlib").Path(dist))
        check(not problems, f"شجرة كاملة طلعت فيها مشاكل: {problems}")
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(dist, ignore_errors=True)


def case_with_name_pattern() -> None:
    root, dist = scenario(
        {"main.py": "", "registry.py": SOURCE_WITH_NAME, "models_manifest.json": "{}"},
        {"haseela.exe": ""},
    )
    try:
        expected = guard.expected_paths(__import__("pathlib").Path(root))
        check("models_manifest.json" in expected, "with_name ما اتحلّش لاسم الملف")
        problems = guard.check_expected_present(expected, __import__("pathlib").Path(dist))
        check(any("models_manifest.json" in item for item in problems), "with_name الناقص عدّى")
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(dist, ignore_errors=True)


def case_generated_files() -> None:
    root, dist = scenario({"main.py": "", "app.py": ""}, {"haseela.exe": ""})
    try:
        expected = guard.expected_paths(__import__("pathlib").Path(root))
        check("_relay_key.txt" in expected, "الملفات المولَّدة وقت البناء مش مطلوبة")
        problems = guard.check_expected_present(expected, __import__("pathlib").Path(dist))
        check(any("_relay_key.txt" in item for item in problems), "ملف مولَّد ناقص عدّى")
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(dist, ignore_errors=True)


def case_dir_mirror() -> None:
    root, dist = scenario(
        {"main.py": "", "resources/a.json": "{}", "resources/deep/b.json": "{}"},
        {"haseela.exe": "", "resources/a.json": "{}"},
    )
    try:
        problems = guard.check_dir_mirror(__import__("pathlib").Path(root), __import__("pathlib").Path(dist))
        check(any("resources/deep/b.json" in item for item in problems), "مرآة المجلدات ما لقطتش ملف جوه مجلد فرعي")
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(dist, ignore_errors=True)


def case_native_dependency() -> None:
    root = tempfile.mkdtemp(prefix="guard-native-")
    try:
        os.makedirs(os.path.join(root, "lib"))
        with open(os.path.join(root, "lib", "engine.pyd"), "wb") as handle:
            handle.write(fake_pe("missing_engine.dll"))
        problems = guard.check_native_closure(__import__("pathlib").Path(root))
        check(any("missing_engine.dll" in item for item in problems), "تبعية أصلية ناقصة عدّت")
        with open(os.path.join(root, "missing_engine.dll"), "wb") as handle:
            handle.write(b"MZ")
        problems = guard.check_native_closure(__import__("pathlib").Path(root))
        check(not problems, f"تبعية موجودة اتقال عليها ناقصة: {problems}")
        with open(os.path.join(root, "lib", "system.pyd"), "wb") as handle:
            handle.write(fake_pe("KERNEL32.dll"))
        problems = guard.check_native_closure(__import__("pathlib").Path(root))
        check(not problems, f"DLL من ويندوز اتحسبت ناقصة: {problems}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def case_qt_plugins() -> None:
    root = tempfile.mkdtemp(prefix="guard-qt-")
    try:
        write(os.path.join(root, "PySide6", "QtMultimedia.pyd"))
        problems = guard.check_qt_plugins(__import__("pathlib").Path(root))
        check(any("platforms/qwindows.dll" in item for item in problems), "غياب platforms عدّى")
        for name in guard.QT_REQUIRED_PLUGINS:
            write(os.path.join(root, "PySide6", "qt-plugins", name))
        write(os.path.join(root, "PySide6", "qt-plugins", "multimedia", "ffmpegmediaplugin.dll"))
        write(os.path.join(root, "qt6multimedia.dll"))
        problems = guard.check_qt_plugins(__import__("pathlib").Path(root))
        check(not problems, f"حزمة Qt كاملة طلعت ناقصة: {problems}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def case_zip_parity() -> None:
    root = tempfile.mkdtemp(prefix="guard-zip-")
    try:
        dist = os.path.join(root, "dist")
        write(os.path.join(dist, "haseela.exe"))
        write(os.path.join(dist, "resources", "a.json"), "{}")
        archive_path = os.path.join(root, "portable.zip")
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.write(os.path.join(dist, "haseela.exe"), "haseela.exe")
        problems = guard.check_zip_matches_dist(
            __import__("pathlib").Path(archive_path), __import__("pathlib").Path(dist)
        )
        check(any("resources/a.json" in item for item in problems), "ملف في التوزيع ومش في الـzip عدّى")
        with zipfile.ZipFile(archive_path, "a") as archive:
            archive.write(os.path.join(dist, "resources", "a.json"), "resources/a.json")
        problems = guard.check_zip_matches_dist(
            __import__("pathlib").Path(archive_path), __import__("pathlib").Path(dist)
        )
        check(not problems, f"zip مطابق اتقال عليه ناقص: {problems}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def case_build_yml_coverage() -> None:
    root = tempfile.mkdtemp(prefix="guard-yml-")
    try:
        build_yml = os.path.join(root, "build.yml")
        write(build_yml, "python -m nuitka --include-data-dir=resources=resources main.py\n")
        expected = {"resources/a.json": "x.py:1", "models_manifest.json": "r.py:35", "bin/tool.exe": "t.py:9"}
        problems = guard.check_build_yml_coverage(expected, __import__("pathlib").Path(build_yml))
        check(any("models_manifest.json" in item for item in problems), "ملف جذري مش مشحون عدّى")
        check(any("bin/" in item for item in problems), "مجلد مش مشحون عدّى")
        check(not any("resources" in item for item in problems), "مجلد مشحون اتقال عليه ناقص")
        write(
            build_yml,
            "python -m nuitka --include-data-dir=resources=resources --include-data-dir=bin=bin "
            "--include-data-file=models_manifest.json=models_manifest.json main.py\n",
        )
        problems = guard.check_build_yml_coverage(expected, __import__("pathlib").Path(build_yml))
        check(not problems, f"تغطية كاملة طلعت ناقصة: {problems}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def case_local_script_drift() -> None:
    root = tempfile.mkdtemp(prefix="guard-local-")
    try:
        build_yml = os.path.join(root, "build.yml")
        ps1 = os.path.join(root, "build_nuitka.ps1")
        bat = os.path.join(root, "build_nuitka.bat")
        flag = "--include-qt-plugins=multimedia"
        write(build_yml, f"python -m nuitka {flag} --include-data-file=x.db=x.db main.py\n")
        write(ps1, "python -m nuitka --include-data-file=x.db=x.db main.py\n")
        write(bat, "python -m nuitka --include-data-file=x.db=x.db main.py\n")
        problems = guard.check_local_scripts(
            __import__("pathlib").Path(build_yml), __import__("pathlib").Path(ps1), __import__("pathlib").Path(bat)
        )
        check(
            any("build_nuitka.ps1" in item and "include-qt-plugins" in item for item in problems),
            "فلاج ناقص في الـps1 عدّى",
        )
        check(
            any("build_nuitka.bat" in item and "include-qt-plugins" in item for item in problems),
            "فلاج ناقص في الـbat عدّى",
        )
        for path in (ps1, bat):
            write(path, f"python -m nuitka {flag} --include-data-file=x.db=x.db main.py\n")
        problems = guard.check_local_scripts(
            __import__("pathlib").Path(build_yml), __import__("pathlib").Path(ps1), __import__("pathlib").Path(bat)
        )
        check(not problems, f"سكربتات متطابقة اتقال عليها ناقصة: {problems}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


def case_scan_is_not_blind() -> None:
    """لو المصدر الخاص موجود جنبنا، المسح لازم يلاقي ملفات معروفة."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    source = os.path.join(here, "src")
    if not os.path.isfile(os.path.join(source, "main.py")):
        print("  (تخطّي: كود التطبيق مش موجود جنب المستودع العام)")
        return
    expected = guard.expected_paths(__import__("pathlib").Path(source))
    for name in ("models_manifest.json", "resources/barq", "lib/UniversalSpeech"):
        check(name in expected, f"المسح ما لاقاش {name} في كود التطبيق — الحارس أعمى")


def main() -> int:
    cases = [
        ("ملف بيانات ناقص بيفشل", case_missing_data_file),
        ("نمط with_name بيفشل", case_with_name_pattern),
        ("الملفات المولَّدة وقت البناء مطلوبة", case_generated_files),
        ("مرآة المجلدات بتلقط ملف جوه مجلد فرعي", case_dir_mirror),
        ("تبعية DLL ناقصة بتفشل", case_native_dependency),
        ("إضافات Qt الناقصة بتفشل", case_qt_plugins),
        ("الـzip لازم يطابق التوزيع", case_zip_parity),
        ("تغطية build.yml للملفات الجذرية", case_build_yml_coverage),
        ("السكربتان المحليان لازم يطابقوا build.yml", case_local_script_drift),
        ("المسح مش أعمى على المصدر الحقيقي", case_scan_is_not_blind),
    ]
    for title, case in cases:
        before = len(FAILURES)
        case()
        status = "PASS" if len(FAILURES) == before else "FAIL"
        print(f"  {status}  {title}")

    if FAILURES:
        print("\nRESULT: FAIL")
        for item in FAILURES:
            print(f"  - {item}")
        return 1
    print(f"\nRESULT: PASS ({len(cases)} حالات، الحارس بيفشل على المدخل الغلط وبيمشي على الصح)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
