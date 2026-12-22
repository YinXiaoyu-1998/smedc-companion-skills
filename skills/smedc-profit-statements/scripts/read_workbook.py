"""Bounded local worksheet reader. Never follow links, execute macros or evaluate formulas."""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from zipfile import ZipFile

import xlrd
from defusedxml import ElementTree as xml

MAX_FILE = 16 << 20
MAX_XML = 48 << 20
MAX_SHEETS = 100
MAX_CELLS = 250_000
MAX_TEXT = 8192
CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")


def column(number: int) -> str:
    text = ""
    while number:
        number, rem = divmod(number - 1, 26)
        text = chr(rem + 65) + text
    return text


def sheet(name, hidden):
    return {
        "name": name,
        "hidden": hidden,
        "cells": {},
        "cached": [],
        "merged": [],
        "errors": [],
    }


def put(out, coord, value):
    if value is None or value == "":
        return
    if not CELL.fullmatch(coord) or coord in out["cells"]:
        raise ValueError("Invalid or duplicate cell")
    if len(str(value)) > MAX_TEXT or len(out["cells"]) >= MAX_CELLS:
        raise ValueError("Sheet exceeds cell budget")
    out["cells"][coord] = str(value)


def xls(data):
    with xlrd.open_workbook(
        file_contents=data, on_demand=True, ragged_rows=True, formatting_info=True
    ) as book:
        if book.nsheets > MAX_SHEETS:
            raise ValueError("Too many sheets")
        for i in range(book.nsheets):
            page = book.sheet_by_index(i)
            out = sheet(page.name, bool(page.visibility))
            out["merged"] = [
                f"{column(c + 1)}{r + 1}:{column(d)}{s}"
                for r, s, c, d in page.merged_cells
            ]
            for r in range(page.nrows):
                for c, cell in enumerate(page.row(r), 1):
                    key = f"{column(c)}{r + 1}"
                    if cell.ctype in (xlrd.XL_CELL_ERROR, xlrd.XL_CELL_BOOLEAN):
                        out["errors"].append(key)
                    elif cell.ctype == xlrd.XL_CELL_DATE:
                        put(
                            out,
                            key,
                            xlrd.xldate_as_datetime(
                                cell.value, book.datemode
                            ).isoformat(),
                        )
                    else:
                        put(out, key, cell.value)
            book.unload_sheet(i)
            yield out


def rich_text(node):
    return "".join(t.text or "" for t in node.iterfind(".//{*}t"))


def xlsx(data):
    from io import BytesIO

    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if (
            len(entries) > 1000
            or len(set(archive.namelist())) != len(entries)
            or sum(f.file_size for f in entries) > MAX_XML
            or any(
                f.file_size > 500 * f.compress_size or f.flag_bits & 1 for f in entries
            )
        ):
            raise ValueError("Unsafe, encrypted or oversized archive")
        # Parse only relationships within this archive. Never open arbitrary paths.
        rels = xml.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        paths = {
            r.get("Id"): posixpath.normpath(
                posixpath.join("xl", r.get("Target"))
            ).lstrip("/")
            for r in rels
            if r.get("Type", "").endswith("/worksheet")
            and r.get("TargetMode", "Internal") == "Internal"
        }
        names = xml.fromstring(archive.read("xl/workbook.xml")).findall(
            "{*}sheets/{*}sheet"
        )
        if not 1 <= len(names) <= MAX_SHEETS:
            raise ValueError("Invalid sheet count")
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            with archive.open("xl/sharedStrings.xml") as stream:
                for _, item in xml.iterparse(stream):
                    if item.tag.endswith("}si"):
                        shared.append(rich_text(item))
                        item.clear()
                        if len(shared) > MAX_CELLS:
                            raise ValueError("Oversized string table")
        for tab in names:
            rid = next((v for k, v in tab.attrib.items() if k.endswith("}id")), None)
            if rid not in paths or not paths[rid].startswith("xl/worksheets/"):
                raise ValueError("Unsupported worksheet relationship")
            out = sheet(tab.get("name"), tab.get("state", "visible") != "visible")
            with archive.open(paths[rid]) as stream:
                count = 0
                for _, node in xml.iterparse(stream):
                    if node.tag.endswith("}mergeCell"):
                        out["merged"].append(node.get("ref"))
                    if node.tag.endswith("}row"):
                        node.clear()
                    if not node.tag.endswith("}c"):
                        continue
                    count += 1
                    if count > MAX_CELLS:
                        raise ValueError("Too many worksheet cells")
                    key, kind = node.get("r", ""), node.get("t", "n")
                    if not CELL.fullmatch(key):
                        raise ValueError("Missing or invalid cell reference")
                    val = node.findtext("{*}v")
                    formula = node.find("{*}f") is not None
                    if kind in ("e", "b") or (formula and val in (None, "")):
                        out["errors"].append(key)
                    elif kind == "inlineStr":
                        put(out, key, rich_text(node))
                    elif kind == "s":
                        if not val or not val.isdigit() or int(val) >= len(shared):
                            raise ValueError("Invalid shared string")
                        put(out, key, shared[int(val)])
                    else:
                        put(out, key, val)
                    if formula and key in out["cells"]:
                        out["cached"].append(key)
                    node.clear()
            yield out


def read_book(path: Path):
    if not path.is_file():
        raise ValueError("Expected a workbook file")
    with path.open("rb") as file:
        data = file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError("File exceeds 16 MiB")
    if data.startswith(b"PK\x03\x04"):
        kind, pages = "xlsx", xlsx(data)
    elif data.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
        kind, pages = "xls", xls(data)
    else:
        raise ValueError("Expected an XLS or XLSX workbook")
    result = {"name": path.name, "format": kind, "sheets": {}}
    size = text_size = 0
    for page in pages:
        size += len(page["cells"]) + len(page["errors"])
        text_size += sum(len(v) for v in page["cells"].values())
        if text_size > MAX_FILE:
            raise ValueError("Expanded workbook text too large")
        if size > MAX_CELLS or page["name"] in result["sheets"]:
            raise ValueError("Too many cells or duplicate sheet")
        result["sheets"][page["name"]] = page
    return result
