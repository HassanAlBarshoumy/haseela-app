"""أسماء التستات الفاشلة من report.xml، للـartifact بس.

الـverdict بيطلّع أعداد: «١١٠ فشل». الحارس اللي فشل بيغرق جوه الرقم ومحدش
بيشوف اسمه. السكربت بيطلّع node IDs بس (ملف::تست) مع نوع الفشل، من غير
مسارات مطلقة ولا traceback ولا نص التست.
"""

import sys
import xml.etree.ElementTree as ET


def collect(path):
    try:
        root = ET.parse(path).getroot()
    except Exception as exc:  # تقرير ناقص = انهيار أو تعليق، وده مش فشل تست
        return None, exc
    names = []
    for case in root.iter("testcase"):
        bad = [child for child in case if child.tag in ("failure", "error")]
        if not bad:
            continue
        kind = "error" if any(child.tag == "error" for child in bad) else "failure"
        where = case.get("file") or ""
        if where:
            where = where.replace("\\", "/")
        else:
            where = (case.get("classname") or "").replace(".", "/")
        names.append(f"{kind} {where}::{case.get('name') or ''}")
    return names, None


def main(argv):
    if len(argv) != 3:
        print("usage: failed_names.py REPORT_XML OUT_TXT")
        return 2
    report, out = argv[1], argv[2]
    names, exc = collect(report)
    with open(out, "w", encoding="utf-8") as fh:
        if names is None:
            fh.write(f"no readable report: {exc}\n")
        else:
            fh.write("".join(name + "\n" for name in names))
    print(f"{0 if names is None else len(names)} failing test name(s) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
