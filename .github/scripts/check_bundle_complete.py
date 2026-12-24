#!/usr/bin/env python3
"""حارس الاكتمال النهائي: كل ملف التطبيق بيقراه وقت التشغيل لازم يكون جوّه الحزمة.

**ليه الملف ده موجود.** بيتا ٤٧ طلعت للمستخدم بـ``ManifestError`` وقت استيراد
``tts_models`` جوه خيط النطق، فمات النطق كله: ``models_manifest.json`` كان
بيُقرأ بـ``Path(__file__).with_name(...)`` وسكربت البناء ما كانش بيشحنه. كل
التستات كانت خضرا لأنها بتشتغل من شجرة المصدر، والملف موجود هناك.

فيه طبقتين حماية، ومش تكرار:

1. **طبقة النية** (``check_build_contract.py`` و``tests/test_models_manifest_ships.py``
   في المستودع الخاص): بتقرا *نص* السكربتات وتتأكد إن الشحن مكتوب. سريعة، بلا
   بناء، وبتمسك الغلطة عند الدفع.
2. **طبقة الناتج** (الملف ده): بتشتغل على *المبني نفسه* — ``dist/main.dist``
   بعد البناء وقبل الضغط، وبعدين على الـ``.zip``. بتقارن اللي جوّه بقايمة
   الملفات اللي الكود بيقراها فعلًا.

الطبقة التانية هي اللي كانت هتمسك غلطة ٢٢ ديسمبر، لأن الأولى ما كانتش موجودة
أصلًا، وحتى لو كانت موجودة كانت هتصدّق نص السكربت.

**الست فحوص:**

1. استخراج من المصدر بـAST (مش regex): ``with_name``، و``os.path.join`` و``Path``
   المبنيين على ``__file__``، والثوابت اللي بتتجمّع منها مسارات، والنصوص اللي
   بتبدأ بـ``resources/`` أو ``locales/`` أو ``lib/`` أو ``bin/`` أو
   ``third_party/``. كل مسار بيتحوّل لمساره نسبةً لجذر التطبيق، وأي مسار مش
   موجود في المصدر ومش من المولَّدين وقت البناء بيتسقط (ملفات المستخدم زي
   ``config.json`` مش ملفات حزمة).
2. كل مسار متوقع لازم يكون موجود في مجلد التوزيع، وإلا البناء يفشل باسم الملف
   ومكان قراءته في الكود.
3. مرآة المجلدات: كل ملف في ``resources`` و``locales`` و``lib`` و``bin``
   و``third_party`` في المصدر لازم يكون في التوزيع.
4. إغلاق التبعيات الأصلية: جدول استيراد كل ``.dll/.pyd/.exe`` في التوزيع
   بيتقرأ من الـPE نفسه، وكل تبعية لازم تنحل لملف جوّه التوزيع أو تكون DLL من
   ويندوز. ده اللي بيمسك DLL اتسقطت زي ``mupdfcpp64.dll``.
5. عائلات إضافات Qt اللي التطبيق محتاجها فعلًا.
6. تطابق الـ``.zip`` مع مجلد التوزيع، عشان السكربت ما يقولش حاجة والمنشور يقول
   تانية.

بالإضافة: تغطية ``build.yml`` للملفات الجذرية (نية)، وتطابق فلاجز
``build_nuitka.ps1`` مع ``build.yml`` (السكربت المحلي ما يبناش ناقص في صمت).

بيشتغل بـpython عادي، بلا أي حزمة:

    python3 .github/scripts/check_bundle_complete.py \\
        --source src --dist src/dist/main.dist --zip haseela-windows-portable.zip
"""

from __future__ import annotations

import argparse
import ast
import pathlib
import re
import struct
import sys
import zipfile

# جذور البيانات اللي بتتشحن كاملة، وكل ملف تحت أي واحد منها لازم يكون في الحزمة.
DATA_DIRS = ("resources", "locales", "lib", "bin", "third_party")

# مجلدات مش كود تطبيق: تستات، وأدوات تطوير، وكود خارجي منسوخ.
SKIP_DIRS = {
    "tests",
    "_archive",
    "third_party",
    "scripts",
    "tools",
    "docs",
    ".git",
    ".github",
    ".claude",
    "__pycache__",
}

# ملفات بيولّدها البناء، فمش موجودة في شجرة المصدر لكن لازم تكون في الحزمة.
# أي واحد منها لو غاب، التطبيق بيموت أو بيفقد حاجة كاملة (النطق، التقارير،
# النصوص العربية في Qt، هوية النسخة).
GENERATED_FILES = (
    "_relay_key.txt",
    "resources/changelog.json",
    "resources/build_tag.txt",
    "resources/translations/qtbase_ar.qm",
)

# إضافات Qt اللي التطبيق محتاجها فعلًا. ``platforms`` غيابها معناه البرنامج
# ما بيفتحش أصلًا؛ الباقي بيفقد قدرات (صور، أيقونات، TLS، ستايل ويندوز).
QT_REQUIRED_PLUGINS = (
    "platforms/qwindows.dll",
    "styles/qmodernwindowsstyle.dll",
    "imageformats/qjpeg.dll",
    "imageformats/qgif.dll",
    "imageformats/qico.dll",
    "imageformats/qsvg.dll",
    "iconengines/qsvgicon.dll",
    "tls/qschannelbackend.dll",
)

# DLLs بتيجي مع ويندوز نفسه. أي تبعية مش هنا ومش في الحزمة = تبعية ناقصة.
# مفتاح الحكم إنها نظام: إما بادئة API set، أو اسم في اللستة دي.
SYSTEM_DLL_PREFIXES = ("api-ms-win-", "ext-ms-win-")
SYSTEM_DLLS = frozenset(
    """
    activeds.dll aclui.dll advapi32.dll authz.dll avrt.dll bcrypt.dll cfgmgr32.dll
    comctl32.dll comdlg32.dll comsvcs.dll credui.dll crypt32.dll d2d1.dll d3d11.dll
    d3d12.dll d3d9.dll dbghelp.dll dcomp.dll dnsapi.dll dsound.dll dwmapi.dll
    dwrite.dll dxcompiler.dll dxcore.dll dxgi.dll dxgidebug.dll dxil.dll dxva2.dll
    evr.dll gdi32.dll gdiplus.dll hid.dll icu.dll icuin.dll icuuc.dll imm32.dll
    iphlpapi.dll kernel32.dll kernelbase.dll ksuser.dll mf.dll mfplat.dll
    mfreadwrite.dll mpr.dll msacm32.dll mscms.dll msdia71.dll msi.dll msimg32.dll
    mscoree.dll msvcrt.dll msvfw32.dll ncrypt.dll netapi32.dll ntdll.dll ntdsapi.dll
    odbc32.dll ole32.dll oleacc.dll oleaut32.dll oledlg.dll opengl32.dll pdh.dll
    portabledeviceapi.dll powrprof.dll propsys.dll psapi.dll query.dll rpcrt4.dll
    scardssp.dll sccsccp.dll scrrun.dll secur32.dll setupapi.dll shcore.dll
    shell32.dll shlwapi.dll sspicli.dll syncom.dll tzres.dll uiautomationcore.dll
    urlmon.dll user32.dll userenv.dll uxtheme.dll version.dll wevtapi.dll
    winhttp.dll wininet.dll winmm.dll winspool.drv wldap32.dll ws2_32.dll
    wtsapi32.dll
    """.split()
)


# ---------------------------------------------------------------------------
# ١) استخراج المسارات من المصدر
# ---------------------------------------------------------------------------


class _Resolver:
    """يحوّل تعبير بايثون إلى مسار نسبةً لجذر التطبيق، أو ``None``.

    المسار محسوب من مكان الملف نفسه: ``__file__`` في ملف في الجذر = الجذر، وفي
    ``ui_kit/app.py`` = ``ui_kit``، و``dirname`` بيطلع لفوق درجة. فالتعبير
    ``dirname(dirname(abspath(__file__))) + "resources"`` في ``ui_kit/app.py``
    بيطلع ``resources``، و``dirname(abspath(__file__)) + "lib"`` في
    ``speech.py`` بيطلع ``lib``.
    """

    def __init__(self, module_file: str, constants: dict[str, object]) -> None:
        self.module_file = module_file
        self.module_dir = module_file.rsplit("/", 1)[0] if "/" in module_file else ""
        self.constants = constants

    # -- أدوات ---------------------------------------------------------
    @staticmethod
    def _attr_chain(node: ast.AST) -> list[str]:
        chain: list[str] = []
        while isinstance(node, ast.Attribute):
            chain.append(node.attr)
            node = node.value
        return chain

    def _file_depth(self, node: ast.AST) -> int | None:
        """عدد مرات ``dirname`` فوق ``__file__``، أو ``None`` لو مش مبني عليه."""
        if isinstance(node, ast.Name) and node.id == "__file__":
            return 0
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in ("abspath", "realpath", "absolute", "resolve") and node.args:
                return self._file_depth(node.args[0])
            if name == "Path" and node.args:
                return self._file_depth(node.args[0])
            if name == "dirname" and node.args:
                inner = self._file_depth(node.args[0])
                return None if inner is None else inner + 1
            return None
        if isinstance(node, ast.Attribute):
            if node.attr in ("parent", "parents"):
                inner = self._file_depth(node.value)
                return None if inner is None else inner + 1
            return None
        return None

    def _base(self, depth: int) -> str | None:
        """المجلد الأساس بعد تطبيق ``depth`` مرة ``dirname`` على ``__file__``."""
        if depth < 1:
            return None
        parts = [p for p in self.module_dir.split("/") if p]
        climb = depth - 1
        if climb > len(parts):
            return None
        return "/".join(parts[: len(parts) - climb]) if climb else "/".join(parts)

    def _join(self, base: str, parts: list[str]) -> str | None:
        clean: list[str] = []
        for part in parts:
            part = str(part).replace("\\", "/").strip()
            if not part or part in (".",):
                continue
            if part == "..":
                if not clean:
                    return None
                clean.pop()
                continue
            if part.startswith("/"):
                return None
            clean.append(part)
        if not clean:
            return None
        joined = "/".join(clean)
        return f"{base}/{joined}" if base else joined

    # -- التقييم -------------------------------------------------------
    def resolve(self, node: ast.AST) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value.replace("\\", "/").strip()
            if not value or value.startswith(("/", ":", "http")):
                return None
            if value.startswith(".."):
                return None
            return value
        if isinstance(node, ast.Name):
            if node.id == "__file__":
                return self.module_file
            cached = self.constants.get(node.id)
            if isinstance(cached, str):
                return cached
            return None
        if isinstance(node, ast.Attribute) and node.attr in ("parent", "parents"):
            depth = self._file_depth(node)
            return self._base(depth) if depth is not None else None
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in ("abspath", "realpath", "absolute", "resolve", "Path") and node.args:
                return self.resolve(node.args[0])
            if name in ("open",) and node.args:
                return self.resolve(node.args[0])
            if name in ("read_text", "read_bytes"):
                return self.resolve(func.value) if isinstance(func, ast.Attribute) else None
            if name == "join" and node.args:
                base = self.resolve(node.args[0])
                if base is None:
                    return None
                parts = []
                for arg in node.args[1:]:
                    piece = self.resolve(arg)
                    if piece is None:
                        return None
                    parts.append(piece)
                return self._join(base, parts)
            if name == "with_name" and node.args and len(node.args) == 1:
                base = self.resolve(func.value) if isinstance(func, ast.Attribute) else None
                piece = self.resolve(node.args[0])
                if base is None or piece is None:
                    return None
                # with_name على ملف: خد مجلد الملف.
                folder = base.rsplit("/", 1)[0] if "/" in base else ""
                return self._join(folder, [piece])
            if name == "dirname" and node.args:
                depth = self._file_depth(node)
                return self._base(depth) if depth is not None else None
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            left = self.resolve(node.left)
            if left is None:
                return None
            right = self.resolve(node.right)
            if right is None:
                return None
            return self._join(left, [right])
        return None


def _module_constants(tree: ast.Module, resolver: _Resolver) -> dict[str, object]:
    """ثوابت الوحدة: نصوص عادية، أو مسارات محسوبة من ``__file__``."""
    constants: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        resolved = resolver.resolve(value)
        for target in targets:
            if isinstance(target, ast.Name) and resolved is not None:
                constants[target.id] = resolved
                resolver.constants[target.id] = resolved
    return constants


def _is_dir_prefixed(value: str) -> bool:
    return any(value == d or value.startswith(d + "/") for d in DATA_DIRS)


def _collect_path_names(tree: ast.Module, resolver: _Resolver, rounds: int = 3) -> None:
    """يلمّ أسماء المسارات في أي نطاق، مش الثوابت العامة بس.

    الشيفرة بتبني المسار جوّه الدالة كتير: ``here = dirname(abspath(__file__))``
    بعدين ``join(here, "resources", "barq")``. لو وقفنا على ثوابت الوحدة، النمط
    ده كله بيتسقط والحارس يبقى أعمى على نص الملفات. بنكرّر لثالثة مرور عشان
    السلاسل اللي بتتبني على بعض (``here`` ثم ``RES`` ثم مسار ملف) تتحل.
    """
    for _ in range(rounds):
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            resolved = resolver.resolve(value)
            if resolved is None:
                continue
            for target in targets:
                if isinstance(target, ast.Name) and resolver.constants.get(target.id) != resolved:
                    resolver.constants[target.id] = resolved
                    changed = True
        if not changed:
            return


def expected_paths(root: pathlib.Path) -> dict[str, str]:
    """``{مسار نسبةً لجذر التطبيق: مكان القراءة في الكود}``.

    المسارات اللي مش موجودة في المصدر ومش من المولَّدين وقت البناء بتتسقط: دي
    ملفات بيكتبها البرنامج لنفسه (``config.json``، ``haseela.db``) مش ملفات
    بتتشحن.
    """
    expected: dict[str, str] = {}
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if any(part in SKIP_DIRS for part in rel.split("/")[:-1]):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:  # ملف مكسور أسوأ من إن الحارس يعدّيه
            continue
        resolver = _Resolver(rel, {})
        _module_constants(tree, resolver)
        _collect_path_names(tree, resolver)
        for node in ast.walk(tree):
            candidates: list[str | None] = []
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                if name in ("with_name", "join", "open", "Path", "read_text", "read_bytes"):
                    candidates.append(resolver.resolve(node))
                elif name == "get_data" and len(node.args) == 2:
                    candidates.append(resolver.resolve(node.args[1]))
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                candidates.append(resolver.resolve(node))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if _is_dir_prefixed(node.value.replace("\\", "/")):
                    candidates.append(node.value.replace("\\", "/"))
            for candidate in candidates:
                if not candidate:
                    continue
                candidate = candidate.strip("/")
                if not candidate or candidate in expected:
                    continue
                # ملفات المصدر بتتجمّع جوّه التنفيذي، مش بتتشحن كبيانات.
                if candidate.endswith((".py", ".pyc", ".pyi")):
                    continue
                exists = (root / candidate).exists()
                if not exists and candidate not in GENERATED_FILES:
                    continue
                expected[candidate] = f"{rel}:{getattr(node, 'lineno', 0)}"
    for generated in GENERATED_FILES:
        expected.setdefault(generated, "مولَّد وقت البناء")
    return expected


# ---------------------------------------------------------------------------
# ٢) المقارنة بالتوزيع
# ---------------------------------------------------------------------------


def _dist_files(dist: pathlib.Path) -> set[str]:
    files: set[str] = set()
    for path in dist.rglob("*"):
        if path.is_file():
            files.add(path.relative_to(dist).as_posix())
    return files


def check_expected_present(expected: dict[str, str], dist: pathlib.Path) -> list[str]:
    problems: list[str] = []
    for rel, where in sorted(expected.items()):
        target = dist / rel
        if not target.exists():
            problems.append(f"ناقص من الحزمة: {rel}  (بيُقرأ في {where})")
    return problems


def check_dir_mirror(root: pathlib.Path, dist: pathlib.Path) -> list[str]:
    """كل ملف تحت مجلدات البيانات في المصدر لازم يكون في التوزيع."""
    problems: list[str] = []
    for folder in DATA_DIRS:
        source_root = root / folder
        if not source_root.is_dir():
            continue
        for path in sorted(source_root.rglob("*")):
            rel = path.relative_to(root).as_posix()
            if "__pycache__" in rel or rel.endswith(".pyc"):
                continue
            if path.is_file() and not (dist / rel).is_file():
                problems.append(f"ناقص من الحزمة (مرآة {folder}/): {rel}")
    return problems


# ---------------------------------------------------------------------------
# ٣) إغلاق التبعيات الأصلية (PE import table)
# ---------------------------------------------------------------------------


def read_imports(path: pathlib.Path) -> list[str] | None:
    """أسماء الـDLLs في جدول استيراد ملف PE، أو ``None`` لو مش PE."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe : pe + 4] != b"PE\0\0":
        return None
    sections_count = struct.unpack_from("<H", data, pe + 6)[0]
    optional_size = struct.unpack_from("<H", data, pe + 20)[0]
    optional = pe + 24
    magic = struct.unpack_from("<H", data, optional)[0]
    directories = optional + (112 if magic == 0x20B else 96)
    import_rva = struct.unpack_from("<I", data, directories + 8)[0]
    sections = []
    section_table = optional + optional_size
    for index in range(sections_count):
        offset = section_table + index * 40
        virtual_size, virtual_address, raw_size, raw_offset = struct.unpack_from("<IIII", data, offset + 8)
        sections.append((virtual_address, max(virtual_size, raw_size), raw_offset))

    def to_offset(rva: int) -> int | None:
        for virtual_address, size, raw_offset in sections:
            if virtual_address <= rva < virtual_address + size:
                return raw_offset + (rva - virtual_address)
        return None

    names: list[str] = []
    if not import_rva:
        return names
    offset = to_offset(import_rva)
    if offset is None:
        return names
    while True:
        descriptor = data[offset : offset + 20]
        if len(descriptor) < 20 or descriptor == b"\0" * 20:
            break
        name_rva = struct.unpack_from("<I", descriptor, 12)[0]
        if name_rva:
            name_offset = to_offset(name_rva)
            if name_offset is not None:
                end = data.find(b"\0", name_offset)
                if end > name_offset:
                    names.append(data[name_offset:end].decode("latin-1"))
        offset += 20
    return names


def is_system_dll(name: str) -> bool:
    lowered = name.lower()
    return lowered in SYSTEM_DLLS or lowered.startswith(SYSTEM_DLL_PREFIXES)


def check_native_closure(dist: pathlib.Path) -> list[str]:
    """كل تبعية أصلية لازم تنحل جوّه التوزيع أو تكون DLL من ويندوز."""
    present = {name.lower() for name in _dist_files(dist) for name in (name.rsplit("/", 1)[-1],)}
    problems: list[str] = []
    for path in sorted(dist.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".dll", ".pyd", ".exe"):
            continue
        imports = read_imports(path)
        if not imports:
            continue
        rel = path.relative_to(dist).as_posix()
        missing = sorted({name for name in imports if name.lower() not in present and not is_system_dll(name)})
        if missing:
            problems.append(f"{rel} بيستورد {', '.join(missing)} — مش في الحزمة ومش DLL من ويندوز")
    return problems


# ---------------------------------------------------------------------------
# ٤) إضافات Qt
# ---------------------------------------------------------------------------


def check_qt_plugins(dist: pathlib.Path) -> list[str]:
    plugins = dist / "PySide6" / "qt-plugins"
    problems: list[str] = []
    for name in QT_REQUIRED_PLUGINS:
        if not (plugins / name).is_file():
            problems.append(f"إضافة Qt ناقصة: PySide6/qt-plugins/{name}")
    if (dist / "PySide6" / "QtMultimedia.pyd").is_file():
        if not (plugins / "multimedia" / "ffmpegmediaplugin.dll").is_file():
            problems.append("إضافة Qt ناقصة: PySide6/qt-plugins/multimedia/ffmpegmediaplugin.dll (صوت البطاقات)")
        if not any(path.name.lower().startswith("qt6multimedia") for path in dist.iterdir()):
            problems.append("مكتبة Qt6Multimedia*.dll ناقصة من الحزمة (صوت البطاقات)")
    return problems


# ---------------------------------------------------------------------------
# ٥) تطابق الـzip
# ---------------------------------------------------------------------------


def check_zip_matches_dist(zip_path: pathlib.Path, dist: pathlib.Path) -> list[str]:
    try:
        with zipfile.ZipFile(zip_path) as archive:
            entries = {name.replace("\\", "/").lstrip("/") for name in archive.namelist() if not name.endswith("/")}
    except (OSError, zipfile.BadZipFile) as error:
        return [f"مش قادر أقرا الـzip {zip_path}: {error}"]
    missing = sorted(_dist_files(dist) - entries)
    return [f"في التوزيع ومش في الـzip المنشور: {name}" for name in missing]


# ---------------------------------------------------------------------------
# ٦) طبقة النية: تغطية build.yml وتطابق السكربت المحلي
# ---------------------------------------------------------------------------

_FLAG_RE = re.compile(r"(--include-[A-Za-z0-9-]+)=(\S+)")


def _flag_keys(text: str) -> set[str]:
    """مفاتيح الفلاجز: النوع + الوجهة، بلا مسار المصدر (اللي بيختلف بين سكربت وآخر)."""
    keys: set[str] = set()
    for kind, value in _FLAG_RE.findall(text):
        target = value.split("=")[-1].rstrip("` )\"'").replace("\\", "/").rstrip("/")
        if not target:
            continue
        keys.add(f"{kind}:{target}")
    return keys


def check_build_yml_coverage(expected: dict[str, str], build_yml: pathlib.Path) -> list[str]:
    if not build_yml.is_file():
        return []
    text = build_yml.read_text(encoding="utf-8")
    problems: list[str] = []
    for rel in sorted(expected):
        top = rel.split("/")[0]
        if rel in DATA_DIRS or rel.startswith(tuple(d + "/" for d in DATA_DIRS)):
            if top in DATA_DIRS and f"--include-data-dir={top}={top}" not in text:
                problems.append(f"build.yml مش بيشحن مجلد {top}/ (فيه {rel})")
            continue
        if "/" in rel:
            continue
        if f"--include-data-file={rel}={rel}" not in text and f"--include-data-files={rel}={rel}" not in text:
            problems.append(f"build.yml مش بيشحن {rel} (بيُقرأ في {expected[rel]})")
    return problems


def check_local_scripts(build_yml: pathlib.Path, ps1: pathlib.Path, bat: pathlib.Path) -> list[str]:
    """السكربت المحلي لازم يشحن كل حاجة البناء الحقيقي بيشحنها.

    قبل كده كان ناقص ٧ إعدادات، فبناء محلي طلع بلا تشكيل وبلا قراءة كتب وبلا
    صوت بطاقات — ولسه شكله ناجح. الفحص هنا بيقفل الباب ده.
    """
    if not build_yml.is_file() or not ps1.is_file():
        return []
    wanted = _flag_keys(build_yml.read_text(encoding="utf-8"))
    have = _flag_keys(ps1.read_text(encoding="utf-8"))
    problems = [f"{ps1.name} ناقص فلاج موجود في build.yml: {key}" for key in sorted(wanted - have)]
    if bat.is_file() and "build_nuitka.ps1" not in bat.read_text(encoding="utf-8"):
        problems.append(f"{bat.name} مش بينادي build_nuitka.ps1 — نسختين من نفس الفلاجز بتفترقا")
    return problems


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="اتأكد إن الحزمة فيها كل حاجة التطبيق بيقراها")
    parser.add_argument("--source", default="src", help="جذر كود التطبيق (فيه main.py)")
    parser.add_argument("--dist", default="src/dist/main.dist", help="مجلد التوزيع المبني")
    parser.add_argument("--zip", default="", help="ملف الـzip المنشور (اختياري، بعد الضغط)")
    parser.add_argument("--build-yml", default=".github/workflows/build.yml", help="ملف البناء الحقيقي")
    parser.add_argument("--local-scripts", default="", help="ps1[,bat] للسكربت المحلي")
    parser.add_argument("--quiet", action="store_true", help="اطبع المشاكل بس")
    args = parser.parse_args(argv)

    root = pathlib.Path(args.source)
    dist = pathlib.Path(args.dist)
    if not (root / "main.py").is_file():
        print(f"FAIL: مفيش {root / 'main.py'} — الفحص محتاج كود التطبيق.")
        return 1
    if not dist.is_dir():
        print(f"FAIL: مجلد التوزيع مش موجود: {dist}")
        return 1

    expected = expected_paths(root)
    sections: list[tuple[str, list[str]]] = [
        ("١) الملفات اللي الكود بيقراها", check_expected_present(expected, dist)),
        ("٢) مرآة مجلدات البيانات", check_dir_mirror(root, dist)),
        ("٣) تبعيات المكتبات الأصلية", check_native_closure(dist)),
        ("٤) إضافات Qt", check_qt_plugins(dist)),
        ("٥) تطابق الـzip", check_zip_matches_dist(pathlib.Path(args.zip), dist) if args.zip else []),
        ("٦) تغطية build.yml", check_build_yml_coverage(expected, pathlib.Path(args.build_yml))),
    ]
    if args.local_scripts:
        parts = [pathlib.Path(part) for part in args.local_scripts.split(",") if part]
        ps1 = parts[0] if parts else pathlib.Path("")
        bat = parts[1] if len(parts) > 1 else pathlib.Path("")
        sections.append(("٧) تطابق السكربت المحلي", check_local_scripts(pathlib.Path(args.build_yml), ps1, bat)))

    total = sum(len(problems) for _, problems in sections)
    if not args.quiet:
        print(f"المسارات المتوقعة من المصدر: {len(expected)}")
        print(f"ملفات التوزيع: {len(_dist_files(dist))}")
    if total:
        print(f"FAIL: الحزمة ناقصة — {total} مشكلة")
        for title, problems in sections:
            if not problems:
                continue
            print(f"\n{title}:")
            for problem in problems:
                print(f"  - {problem}")
        print(
            "\nالحزمة مش بتاخد كل حاجة التطبيق بيقراها. الملفات دي بتشتغل في "
            "التستات (من شجرة المصدر) وبتفشل عند المستخدم."
        )
        return 1

    if not args.quiet:
        print("\nPASS: الحزمة كاملة — كل ملف بيُقرأ وقت التشغيل موجود، والتبعيات الأصلية مغلقة.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
