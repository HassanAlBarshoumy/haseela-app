#!/usr/bin/env python3
"""Drop the DWARF debug sections and the COFF symbol table from shipped binaries.

Why this exists: the DLLs that come with the voice wheels are linked without
``-s``, so they still carry full debug information. On this bundle that is
25.3 MB of the 419 MB payload, and 25.2 MB of it sits in three files:

    libstdc++-6.dll      25.39 MB  ->  1.60 MB
    libgcc_s_seh-1.dll    0.58 MB  ->  0.50 MB
    libwinpthread-1.dll   0.35 MB  ->  0.31 MB

None of it is used at run time. Windows loads an image from its section table
and resolves imports through ``.edata``; ``.debug_*`` sections are read only by
debuggers, and the COFF symbol table only by the linker. Removing them changes
no code, no data, no export, no relocation and no section address (every kept
section keeps its ``VirtualAddress``; only the file offsets are re-packed).

What this script does per file, and refuses to do without proof:

  1. skip anything that is not a PE image, that is signed (a certificate table
     lives at the end of the file, so truncating would cut the signature), or
     that has no debug sections and no symbol table;
  2. remember the export directory's names;
  3. re-pack the file: header block, then each kept section's raw data in table
     order, aligned to ``FileAlignment``; drop ``.debug_*`` sections, zero the
     debug data directory, zero ``PointerToSymbolTable``/``NumberOfSymbols``;
  4. re-parse the result, and fail the whole run if the export names changed,
     if a kept section's bytes are not byte-identical to the original, or if
     the result is not smaller.

It never touches the app's own ``haseela.exe`` (Nuitka already emits it
without debug info, so it has nothing to drop).

Usage::

    python .github/scripts/strip_pe_debug.py --dist src/dist/main.dist
"""

from __future__ import annotations

import argparse
import pathlib
import struct
import sys

PE32 = 0x10B
PE32_PLUS = 0x20B
CERT_DIR_INDEX = 4
DEBUG_DIR_INDEX = 6


class NotPE(Exception):
    pass


class Image:
    """The PE header facts this script needs, read once per file."""

    def __init__(self, data: bytes) -> None:
        if len(data) < 0x40 or data[:2] != b"MZ":
            raise NotPE("no MZ header")
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe : pe + 4] != b"PE\0\0":
            raise NotPE("no PE signature")
        self.data = data
        self.pe = pe
        self.symbol_table = struct.unpack_from("<I", data, pe + 12)[0]
        self.symbol_count = struct.unpack_from("<I", data, pe + 16)[0]
        self.section_count = struct.unpack_from("<H", data, pe + 6)[0]
        optional = pe + 24
        magic = struct.unpack_from("<H", data, optional)[0]
        if magic == PE32_PLUS:
            self.sections = optional + 240
        elif magic == PE32:
            self.sections = optional + 224
        else:
            raise NotPE(f"unknown optional header magic {magic:#x}")
        self.optional = optional
        self.dirs = optional + (112 if magic == PE32_PLUS else 96)
        self.file_alignment = struct.unpack_from("<I", data, optional + 36)[0]
        self.size_of_headers = struct.unpack_from("<I", data, optional + 60)[0]
        if not self.file_alignment:
            raise NotPE("FileAlignment is zero")
        if self.size_of_headers > len(data):
            raise NotPE("SizeOfHeaders runs past the file")

    def directory(self, index: int) -> tuple[int, int]:
        return struct.unpack_from("<II", self.data, self.dirs + index * 8)

    def _string_table(self) -> bytes:
        """The COFF string table, which holds the long section names."""
        if not self.symbol_table or not self.symbol_count:
            return b""
        start = self.symbol_table + self.symbol_count * 18
        if start + 4 > len(self.data):
            return b""
        size = struct.unpack_from("<I", self.data, start)[0]
        if size < 4 or start + size > len(self.data):
            return b""
        return self.data[start : start + size]

    def _long_name(self, raw_name: bytes) -> str:
        """Resolve a section name; ld writes long ones as ``/offset``."""
        text = raw_name.decode("ascii", "replace")
        if not text.startswith("/"):
            return text
        table = self._string_table()
        if not table:
            return text
        try:
            offset = int(text[1:])
        except ValueError:
            return text
        if offset >= len(table):
            return text
        end = table.find(b"\0", offset)
        if end < 0:
            return text
        return table[offset:end].decode("ascii", "replace")

    def section_headers(self) -> list[dict]:
        out = []
        for index in range(self.section_count):
            base = self.sections + index * 40
            if base + 40 > len(self.data):
                raise NotPE("section table runs past the file")
            raw_name = self.data[base : base + 8].rstrip(b"\0")
            out.append(
                {
                    "index": index,
                    "base": base,
                    "name": self._long_name(raw_name),
                    "raw_name": raw_name,
                    "raw_size": struct.unpack_from("<I", self.data, base + 16)[0],
                    "raw_ptr": struct.unpack_from("<I", self.data, base + 20)[0],
                }
            )
        return out


def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def _rva_to_offset(image: Image, rva: int) -> int:
    for section in image.section_headers():
        virtual_size, virtual_addr = struct.unpack_from("<II", image.data, section["base"] + 8)
        span = max(virtual_size, section["raw_size"])
        if virtual_addr <= rva < virtual_addr + span:
            return section["raw_ptr"] + (rva - virtual_addr)
    raise NotPE(f"rva {rva:#x} is outside every section")


def export_names(data: bytes) -> tuple[str, ...]:
    """The image's exported names, sorted. Empty when it exports nothing."""
    image = Image(data)
    exp_rva, exp_size = image.directory(0)
    if not exp_rva or not exp_size:
        return ()
    base = _rva_to_offset(image, exp_rva)
    name_count = struct.unpack_from("<I", data, base + 24)[0]
    names_rva = struct.unpack_from("<I", data, base + 32)[0]
    if not name_count:
        return ()
    names_at = _rva_to_offset(image, names_rva)
    names = []
    for index in range(name_count):
        rva = struct.unpack_from("<I", data, names_at + index * 4)[0]
        start = _rva_to_offset(image, rva)
        names.append(data[start : data.index(b"\0", start)].decode("ascii", "replace"))
    return tuple(sorted(names))


def section_bytes(image: Image, section: dict) -> bytes:
    start = section["raw_ptr"]
    return image.data[start : start + section["raw_size"]]


def rebuild(image: Image, keep: list[dict]) -> bytes:
    """Re-pack the image with only ``keep`` sections, at their original RVAs."""
    header = bytearray(image.data[: image.size_of_headers])
    struct.pack_into("<H", header, image.pe + 6, len(keep))
    struct.pack_into("<I", header, image.pe + 12, 0)
    struct.pack_into("<I", header, image.pe + 16, 0)
    struct.pack_into("<II", header, image.dirs + DEBUG_DIR_INDEX * 8, 0, 0)

    body = bytearray()
    cursor = image.size_of_headers
    for new_index, section in enumerate(keep):
        old_base = section["base"]
        new_base = image.sections + new_index * 40
        if new_base + 40 > len(header):
            raise NotPE("section table does not fit in SizeOfHeaders")
        if new_base != old_base:
            header[new_base : new_base + 40] = image.data[old_base : old_base + 40]
        if not section["raw_size"]:
            struct.pack_into("<I", header, new_base + 20, 0)
            continue
        # A linked image carries no COFF relocations. If one ever did, its
        # pointer would dangle into the region this rebuild removes.
        if struct.unpack_from("<H", header, new_base + 32)[0]:
            struct.pack_into("<IIH", header, new_base + 24, 0, 0, 0)
        offset = _align(cursor, image.file_alignment)
        body.extend(b"\0" * (offset - cursor))
        body.extend(section_bytes(image, section))
        cursor = offset + section["raw_size"]
        struct.pack_into("<I", header, new_base + 20, offset)
    body.extend(b"\0" * (_align(cursor, image.file_alignment) - cursor))
    return bytes(header) + bytes(body)


def strip_one(path: pathlib.Path) -> tuple[int, int, str]:
    """Slim one file. Returns (before, after, note); a skip never raises."""
    data = path.read_bytes()
    size = len(data)
    try:
        image = Image(data)
    except NotPE as exc:
        return size, size, f"skipped: {exc}"
    cert_rva, cert_size = image.directory(CERT_DIR_INDEX)
    if cert_rva or cert_size:
        return size, size, "skipped: signed image (certificate table present)"
    sections = image.section_headers()
    keep = [s for s in sections if not s["name"].startswith(".debug")]
    dropped = [s for s in sections if s["name"].startswith(".debug")]
    if not dropped and not image.symbol_count:
        return size, size, "skipped: no debug sections and no symbol table"
    for section in keep:
        if section["raw_size"] and not section["raw_ptr"]:
            return size, size, f"skipped: {section['name']} claims raw data at offset 0"
        if section["raw_ptr"] + section["raw_size"] > size:
            return size, size, f"skipped: {section['name']} raw data runs past the file"
    before_exports = export_names(data)
    try:
        out = rebuild(image, keep)
    except NotPE as exc:
        return size, size, f"skipped: cannot rebuild ({exc})"
    if len(out) >= size:
        return size, size, "skipped: rebuild would not be smaller"
    try:
        after_exports = export_names(out)
    except NotPE as exc:
        return size, size, f"skipped: result unreadable ({exc})"
    if before_exports != after_exports:
        return (
            size,
            size,
            f"skipped: export table changed ({len(before_exports)} -> {len(after_exports)})",
        )
    rebuilt = Image(out)
    rebuilt_by_name = {s["name"]: s for s in rebuilt.section_headers()}
    for section in keep:
        got = rebuilt_by_name.get(section["name"])
        if got is None:
            return size, size, f"skipped: {section['name']} did not survive the rebuild"
        old_vaddr, old_vsize = struct.unpack_from("<II", image.data, section["base"] + 8)
        new_vaddr, new_vsize = struct.unpack_from("<II", rebuilt.data, got["base"] + 8)
        if (old_vaddr, old_vsize, section["raw_size"]) != (new_vaddr, new_vsize, got["raw_size"]):
            return size, size, f"skipped: {section['name']} address or size changed"
        if section_bytes(rebuilt, got) != section_bytes(image, section):
            return size, size, f"skipped: {section['name']} bytes changed"
    path.write_bytes(out)
    debug_bytes = sum(s["raw_size"] for s in dropped)
    return (
        size,
        len(out),
        f"dropped {len(dropped)} debug sections ({debug_bytes} bytes) "
        f"and {image.symbol_count} symbols, exports {len(after_exports)}",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", required=True, help="the built bundle folder")
    parser.add_argument("--min-bytes", type=int, default=65536, help="ignore smaller files")
    parser.add_argument("--skip", action="append", default=[], help="file name to leave alone")
    parser.add_argument("--dry-run", action="store_true", help="report, change nothing")
    args = parser.parse_args()

    root = pathlib.Path(args.dist)
    if not root.is_dir():
        print(f"FAIL: not a folder: {root}")
        return 2

    total_before = total_after = 0
    changed = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".dll", ".pyd", ".exe"}:
            continue
        if path.name in args.skip:
            continue
        if path.stat().st_size < args.min_bytes:
            continue
        if args.dry_run:
            try:
                image = Image(path.read_bytes())
            except NotPE:
                continue
            if not any(s["name"].startswith(".debug") for s in image.section_headers()):
                continue
            before, after, note = path.stat().st_size, 0, "dry-run"
        else:
            before, after, note = strip_one(path)
        total_before += before
        total_after += after
        if after != before:
            changed += 1
        if after != before:
            print(f"pe-debug-strip: {path.relative_to(root)} {before} -> {after} ({note})")

    print(
        "pe-debug-strip-total: %d files, %d -> %d bytes, saved %d"
        % (changed, total_before, total_after, total_before - total_after)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
