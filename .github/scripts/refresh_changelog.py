#!/usr/bin/env python3
"""يولّد ``changelog.json`` المنشور على ``main`` من GitHub Releases API.

التطبيق بيقرا الملف ده كملف ثابت
(``raw.githubusercontent.com/.../main/changelog.json``) قبل ما يسأل الـAPI،
فلو الملف اتجمّد النافذة بتفضل بتوري إصدار قديم. قبل كده كان بيتحدّث بالإيد،
فبقى فيه خطوة نشر تلقائية (``.github/workflows/changelog-refresh.yml``)
بتنادي السكربت ده عند كل نشر أو تعديل إصدار.

بيكتب الحقول اللي ``changelog.py`` بيقراها بس (tag_name, name, body,
published_at, html_url, prerelease) — كائن الـAPI الكامل بيجيب معاه أصول
ومرفقات بتضخّم الملف بلا فايدة.
"""
import json
import os
import sys
import urllib.request

REPO = os.environ.get("REPO") or os.environ.get("GITHUB_REPOSITORY") or "HassanAlBarshoumy/haseela-app"
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
OUT = os.environ.get("OUT") or "changelog.json"
FIELDS = ("tag_name", "name", "body", "published_at", "html_url", "prerelease")


def fetch_page(page):
    url = "https://api.github.com/repos/%s/releases?per_page=100&page=%d" % (REPO, page)
    headers = {"Accept": "application/vnd.github+json"}
    if TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def collect():
    releases = []
    page = 1
    while True:
        chunk = fetch_page(page)
        if not chunk:
            break
        releases.extend(chunk)
        page += 1
        if page > 20:
            raise SystemExit("too many release pages; refusing to guess")
    entries = []
    for release in releases:
        if release.get("draft"):
            continue
        tag = release.get("tag_name") or ""
        if not tag:
            continue
        entry = {
            "tag_name": tag,
            "name": release.get("name") or tag,
            "body": release.get("body") or "",
            "published_at": release.get("published_at") or "",
            "html_url": release.get("html_url") or "",
            "prerelease": bool(release.get("prerelease")),
        }
        entries.append({key: entry[key] for key in FIELDS})
    entries.sort(key=lambda item: item["published_at"] or "", reverse=True)
    return entries


def previous_newest(path):
    try:
        with open(path, encoding="utf-8") as handle:
            old = json.load(handle)
    except (OSError, ValueError):
        return ""
    if not isinstance(old, list):
        return ""
    stamps = [item.get("published_at") or "" for item in old if isinstance(item, dict)]
    return max(stamps) if stamps else ""


def main():
    entries = collect()
    if not entries:
        print("::error::the Releases API returned no published release", file=sys.stderr)
        return 1
    newest = entries[0]["published_at"]
    old_newest = previous_newest(OUT)
    # حارس التراجع: رد API ناقص أو قديم ما ينزلش بالملف المنشور لورا.
    if old_newest and newest < old_newest:
        print(
            "::error::API newest release (%s) is older than the published file (%s); refusing to rewrite"
            % (newest, old_newest),
            file=sys.stderr,
        )
        return 1
    text = json.dumps(entries, ensure_ascii=False, indent=1) + "\n"
    json.loads(text)
    with open(OUT, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print("wrote %s: %d entries, newest %s (%s)" % (OUT, len(entries), entries[0]["tag_name"], newest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
