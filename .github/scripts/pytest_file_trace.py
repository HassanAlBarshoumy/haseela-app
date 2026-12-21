"""بلجن تشخيص: يطبع اسم ملف التست قبل تشغيله، سطر واحد لكل ملف.

ليه: انهيار أصلي (0xC0000005) بيقتل pytest قبل ما يكتب ``report.xml``، فما
يبقاش فيه أي أثر لأي تست كان شغال، وسطر «no readable shard report» لوحده ما
بيقدرش يقول مين المسؤول. مع السطر ده، آخر ``[file]`` في المخرجات هو الملف
اللي كان بيتشغّل وقت الانهيار.

مش بيغيّر سلوك أي تست: مفيش hook بيعدّل نتيجة، ومفيش fixture بتتحقن. الكتابة
بتروح لـ``TerminalWriter`` (stdout الحقيقي مش متخزّن في capture التست)،
وبتتفلش بعد كل سطر — من غير الفلاش، البافر بتاع Python بيضيع مع الانهيار
الجامد فما يوصلش السطر للوج.

بيتشغّل بـ``-p pytest_file_trace`` مع ``PYTHONPATH`` على مجلد الملف ده.
"""

_seen = set()
_config = None


def pytest_configure(config):
    global _config
    _config = config


def pytest_runtest_logstart(nodeid, location):
    path = nodeid.split("::")[0]
    if path in _seen:
        return
    _seen.add(path)
    if _config is None:
        return
    writer = _config.get_terminal_writer()
    # pytest 9: TerminalWriter عنده line() مش write_line().
    writer.line(f"[file] {path}")
    try:
        writer.flush()
    except AttributeError:
        pass
