"""Excel cells in workbook order. No recalculation or external lookups."""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timedelta
from xml.etree import ElementTree as ET

from local_call_assistant.live_help.documents import MAX_CHARS, Reason, Refused, Text

_DATE = {*range(14, 18), 22, *range(27, 32), 34, 35, 36, *range(50, 55), 57, 58}
_TIME = {18, 19, 20, 21, 32, 33, 45, 47, 55, 56}
_LITERAL = re.compile(r'"[^"]*"|\\.|_.|\*.|\[(?![hms]+\])[^\]]*\]', re.I)


def _format(number: int, custom: dict[int, str]) -> str:
    if number in custom:
        code = _LITERAL.sub("", custom[number].lower())
        if ";" in code and any(not piece.strip() for piece in code.split(";")):
            return "hidden"
        if re.search(r"\[[hms]+\]", code):
            return "elapsed"
        if re.search("[yd]", code):
            return "date"
        if re.search("[hs]", code):
            return "time"
        if "m" in code:
            return "date"
        if not code.strip("; "):
            return "hidden"
    elif number in _DATE:
        return "date"
    elif number in _TIME:
        return "time"
    elif number == 46:
        return "elapsed"
    elif number >= 164:
        raise Refused()
    return ""


def _styles(root: ET.Element | None) -> list[str]:
    if root is None:
        return [""]
    custom = {int(n.attrib["numFmtId"]): n.attrib["formatCode"]
              for n in root.findall("numFmts/numFmt")}
    return [_format(int(x.get("numFmtId", "0")), custom)
            for x in root.findall("cellXfs/xf")] or [""]


def _date(value: str, kind: str, mac: bool) -> str:
    serial = float(value)
    if serial < 0:
        raise Refused()
    if kind == "elapsed":
        return str(timedelta(days=serial))
    epoch = datetime(1904, 1, 1) if mac else datetime(1899, 12, 31)
    # Excel's 1900 system counts a fictitious leap day.
    if not mac and 60 <= serial < 61 and kind == "date":
        raise Refused()
    if not mac and serial >= 61:
        serial -= 1
    date = epoch + timedelta(milliseconds=round(serial * 86400000))
    if kind == "time":
        return date.time().isoformat()
    return date.isoformat(" ") if date.time() != datetime.min.time() else date.date().isoformat()


def _flag(value: str) -> bool:
    if value not in {"0", "1", "true", "false"}:
        raise Refused()
    return value in {"1", "true"}


def _string(value: str) -> str:
    # OOXML's character escapes can also split words across rich text runs.
    return re.sub(r"_x([0-9a-f]{4})_", lambda m: chr(int(m[1], 16)), value, flags=re.I)


def _rich(node: ET.Element) -> str:
    # Preserve run adjacency, excluding phonetic guides from display.
    return "".join(_string(t.text or "") for child in node if child.tag in {"r", "t"}
                   for t in ([child] if child.tag == "t" else child.findall("t")))


def _cell(cell: ET.Element, shared: list[str], fmt: str, mac: bool, text: Text) -> str | None:
    kind = cell.get("t", "n")
    value = cell.findtext("v", "")
    formula = cell.find("f")
    if formula is not None:
        text.add(formula.text or "")
        if kind not in {"n", "str", "d", "b", "e", "s"}:
            raise Refused()
        if cell.find("v") is None or (not value and kind != "str"):
            text.missing_results += 1
            return None
    if kind == "inlineStr":
        return _rich(cell.find("is"))
    if kind == "s":
        if not value.isdecimal():
            raise Refused()
        return shared[int(value)]
    if kind not in {"n", "str", "d", "b", "e"}:
        raise Refused()
    if kind == "n" and value and fmt in {"date", "time", "elapsed"}:
        text.add(value)
        return _date(value, fmt, mac)
    return _string(value)


def _column(ref: str) -> int:
    match = re.fullmatch(r"([A-Z]{1,3})[1-9][0-9]*", ref)
    if not match:
        raise Refused()
    index = 0
    for letter in match[1]:
        index = 26 * index + ord(letter) - 64
    if index > 16384:
        raise Refused()
    return index


def _columns(root: ET.Element) -> tuple[set[int], dict[int, int]]:
    hidden, styles = set(), {}
    for col in root.findall("cols/col"):
        left, right = int(col.attrib["min"]), int(col.attrib["max"])
        if not 1 <= left <= right <= 16384:
            raise Refused()
        indices = range(left, right + 1)
        if _flag(col.get("hidden", "0")) or float(col.get("width", "1")) <= 0:
            hidden.update(indices)
        if "style" in col.attrib:
            styles.update(dict.fromkeys(indices, int(col.attrib["style"])))
    return hidden, styles


def _sheet(root: ET.Element, visible: bool, shared: list[str], styles: list[str],
           mac: bool, text: Text) -> None:
    if root.tag != "worksheet" or root.find("sheetData") is None:
        raise Refused()
    hidden, defaults = _columns(root)
    layout = root.find("sheetFormatPr")
    zero = layout is not None and _flag(layout.get("zeroHeight", "0"))
    rows = []
    width = size = 0
    for row in root.findall("sheetData/row"):
        show = visible and not _flag(row.get("hidden", "1" if zero else "0"))
        show = show and float(row.get("ht", "1")) > 0
        fields = {}
        last = 0
        for cell in row.findall("c"):
            col = _column(cell.attrib["r"]) if "r" in cell.attrib else last + 1
            if col <= last or col > 16384:
                raise Refused()
            last = col
            index = int(cell.get("s", row.get("s", defaults.get(col, 0))))
            if not 0 <= index < len(styles):
                raise Refused()
            fmt = styles[index]
            value = _cell(cell, shared, fmt, mac, text)
            if not show or col in hidden or fmt == "hidden":
                text.add(value or "")
            elif value is None:
                width = max(width, col)
            elif value:
                size += len(value)
                fields[col] = value
                width = max(width, col)
        if fields:
            rows.append(fields)
        if size + len(rows) * width > MAX_CHARS:
            raise Refused(Reason.LARGE)
    if rows:
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, delimiter="\t")
        columns = [i for i in range(1, width + 1) if i not in hidden]
        for fields in rows:
            writer.writerow(fields.get(i, "") for i in columns)
        text.add(stream.getvalue().removesuffix("\r\n"), visible=True)


def workbook(parts: dict[str, ET.Element], links: dict[str, dict[str, str]], text: Text) -> None:
    main = "xl/workbook.xml"
    book = parts[main]
    props = book.find("workbookPr")
    mac = props is not None and _flag(props.get("date1904", "0"))
    styles = _styles(parts.get("xl/styles.xml"))
    shared = []
    for name, root in parts.items():
        if name == "xl/sharedStrings.xml":
            for item in root.findall("si"):
                shared.append(_rich(item))
                text.add(shared[-1])
        elif "comment" in name.lower() or "comment" in root.tag.lower():
            for node in root.iter():
                if node.tag == "text":
                    text.add(_rich(node))
                elif node.text and node.text.strip():
                    text.add(_string(node.text))
        if name.startswith("xl/"):
            for node in root.iter():
                for key in ("author", "displayName", "userId", "tooltip", "prompt", "error"):
                    if key in node.attrib:
                        text.add(_string(node.attrib[key]))
                if node.tag in {"definedName", "oddHeader", "oddFooter", "evenHeader",
                                "evenFooter", "firstHeader", "firstFooter", "rPh"}:
                    text.add("".join(node.itertext()))
    seen = set()
    for sheet in book.findall("sheets/sheet"):
        name = links[main][sheet.attrib["r:id"]]
        state = sheet.get("state", "visible")
        if name in seen or state not in {"visible", "hidden", "veryHidden"}:
            raise Refused()
        seen.add(name)
        text.add(_string(sheet.attrib["name"]))
        _sheet(parts[name], state == "visible", shared, styles, mac, text)
    if not seen or any(node.tag == "worksheet" and name not in seen for name, node in parts.items()):
        raise Refused()
