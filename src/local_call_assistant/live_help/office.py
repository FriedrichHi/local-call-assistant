"""Read Office XML in memory. Package names are dictionary keys only."""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
from copy import copy
from datetime import datetime
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from local_call_assistant.live_help.documents import MAX_ENTRIES, Reason, Refused, Text

MAX_UNPACKED = 200 * 1024 * 1024
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_OLE = bytes.fromhex("d0cf11e0a1b11ae1")


def xml(data: bytes) -> ET.Element:
    # Parse the exact Unicode string inspected here. A second encoding decision
    # inside Expat could otherwise hide a declaration (e.g. UTF-16).
    source = data.decode("utf-8-sig")
    if "\0" in source or re.search(r"<!\s*(DOCTYPE|ENTITY)\b", source, re.I):
        raise Refused()
    return ET.fromstring(source)


def _unpack(archive: zipfile.ZipFile) -> dict[str, ET.Element]:
    parts = {}
    seen = set()
    remaining = MAX_UNPACKED
    for entry in archive.infolist():
        name = entry.filename
        if entry.flag_bits & 1:
            raise Refused(Reason.LOCKED)
        if (name.casefold() in seen or name != entry.orig_filename or "\\" in name
                or name.startswith("/") or posixpath.normpath(name) != name.rstrip("/")
                or ".." in name.split("/") or entry.compress_type not in (0, 8)):
            raise Refused()
        seen.add(name.casefold())
        if len(seen) > MAX_ENTRIES:
            raise Refused(Reason.LARGE)
        # ZipExtFile normally truncates inflation at the *claimed* file_size.
        bounded = copy(entry)
        bounded.file_size = remaining + 2
        data = bytearray()
        with archive.open(bounded) as stream:
            while chunk := stream.read(min(65536, remaining + 1)):
                remaining -= len(chunk)
                if remaining < 0:
                    raise Refused(Reason.LARGE)
                data.extend(chunk)
        if len(data) != entry.file_size:
            raise Refused()
        if name.lower().endswith((".xml", ".rels", ".vml")):
            parts[name] = xml(data)
    return parts


def _links(parts: dict[str, ET.Element]) -> dict[str, dict[str, str]]:
    links = {}
    for name, root in parts.items():
        if not name.endswith(".rels"):
            continue
        base = posixpath.dirname(posixpath.dirname(name))
        owner = posixpath.join(base, posixpath.basename(name)[:-5])
        targets: dict[str, str] = {}
        for link in root:
            if link.get("TargetMode") == "External":
                continue
            key, target = link.attrib["Id"], unquote(link.attrib["Target"])
            target = posixpath.normpath(posixpath.join(base, target)).lstrip("/")
            kind = link.get("Type", "").rsplit("/", 1)[-1]
            required = kind in {"header", "footer", "comments", "footnotes", "endnotes",
                                "worksheet", "sharedStrings", "styles", "core-properties",
                                "extended-properties", "custom-properties", "threadedComment"}
            if key in targets or ((required or target.lower().endswith((".xml", ".vml")))
                                  and target not in parts):
                raise Refused()
            if kind in {"styles", "sharedStrings"} and target != posixpath.join(base, kind + ".xml"):
                raise Refused()
            targets[key] = target
        links[owner] = targets
    return links


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


_PDF_DATE = re.compile(r"(?:D:)?([0-9]{4}(?:[0-9]{2}){0,5})(?:Z|[+-](?:[01][0-9]|2[0-3])'?[0-5][0-9]'?)?")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}"
                       r"(?::[0-9]{2}(?:\.[0-9]+)?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?)?")
_ID = re.compile(r"(?i)(?:uuid:|xmp\.[id]id:)?(?:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
                 r"|(?:0x)?[0-9a-f]{16,})")
_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)*")
_COUNTS = {"Pages", "Words", "Characters", "CharactersWithSpaces", "Lines", "Paragraphs",
           "TotalTime", "DocSecurity"}


def _date(value: str, pdf: bool) -> bool:
    try:
        if pdf and (match := _PDF_DATE.fullmatch(value)):
            digits = match[1]
            # PDF dates may omit lower-order components, down to just the year.
            stamp = digits + "00000101000000"[len(digits):]
            datetime.strptime(stamp, "%Y%m%d%H%M%S")
            return True
        if _ISO_DATE.fullmatch(value):
            datetime.fromisoformat(value)
            return True
    except ValueError:
        return False
    return False


def technical(source: str, field: str, value: str) -> bool:
    """A technical value is exempt only in the field that defines it."""
    if source == "pdf" and field in {"CreationDate", "ModDate", "SourceModified", "M"}:
        return _date(value, pdf=True)
    if source == "xmp" and field in {"CreateDate", "ModifyDate", "MetadataDate", "Date", "when"}:
        return _date(value, pdf=False)
    if source == "docProps/core.xml" and field in {"created", "modified", "lastPrinted"}:
        return _date(value, pdf=False)
    if source == "docProps/app.xml" and field in _COUNTS:
        return bool(re.fullmatch("[0-9]+", value))
    if source in {"pdf", "xmp"} and field == "Trapped":
        return value in {"True", "False", "Unknown"}
    if (source == "xmp" and field in {"InstanceID", "DocumentID", "OriginalDocumentID",
                                      "instanceID", "documentID"}
            or field == "ContentTypeId"):
        return bool(_ID.fullmatch(value))
    if (source == "docProps/app.xml" and field == "AppVersion"
            or source == "docProps/core.xml" and field in {"version", "revision"}
            or source in {"pdf", "xmp"} and field in {"PDFVersion", "Version", "version"}):
        return bool(_VERSION.fullmatch(value))
    return False


def properties(root: ET.Element, text: Text, source: str) -> None:
    content_ids = {child for node in root.iter() if _local(node.tag) == "property"
                   and node.get("name") == "ContentTypeId" for child in node}
    for node in root.iter():
        field = "ContentTypeId" if node in content_ids else _local(node.tag)
        if node.text and node.text.strip() and not technical(source, field, node.text):
            text.add(node.text)
        if node.tail and node.tail.strip():
            text.add(node.tail)
        for key, value in node.attrib.items():
            if not technical(source, _local(key), value):
                text.add(value)


def _normalize(root: ET.Element, namespace: str) -> None:
    for node in root.iter():
        node.tag = node.tag.removeprefix(namespace)
        node.attrib = {k.removeprefix(namespace).replace(_REL, "r:"): v
                       for k, v in node.attrib.items()}


def _vanishes(node: ET.Element) -> bool:
    return any(e.tag in {"vanish", "webHidden", "specVanish"}
               and e.get("val", "1") not in {"0", "false", "off"} for e in node.iter())


def _hidden_styles(styles: ET.Element | None) -> set[str]:
    if styles is None:
        return set()
    defaults = styles.find("docDefaults")
    if defaults is not None and _vanishes(defaults):
        raise Refused()
    hidden: set[str] = set()
    while True:
        before = len(hidden)
        for style in styles.findall("style"):
            parent = style.find("basedOn")
            if _vanishes(style) or (parent is not None and parent.get("val") in hidden):
                if style.get("default") in {"1", "true", "on"}:
                    raise Refused()
                hidden.add(style.attrib["styleId"])
        if len(hidden) == before:
            return hidden


# Only normal body text is displayable. Unknown containers, deleted runs,
# alternate drawing representations and field instructions are check-only.
_BODY = {"document", "body", "tbl", "tr", "tc", "p", "r", "hyperlink", "ins", "moveTo",
         "smartTag", "sdt", "sdtContent", "customXml", "fldSimple", "t", "tab", "br", "cr"}


def _word_part(root: ET.Element, text: Text, body: bool, styles: set[str]) -> None:
    shown, full, hidden = [], [], []

    def visit(node: ET.Element, display: bool) -> None:
        tag = node.tag
        display = display and tag in _BODY
        if tag in {"p", "r", "tr", "tbl"}:
            if len(node.findall(tag + "Pr")) > 1:
                raise Refused()
            props = node.find(tag + "Pr")
            if props is not None and (_vanishes(props) or props.find("hidden") is not None
                                      or any(e.get("val") in styles for e in props
                                             if e.tag.endswith("Style"))):
                display = False
        if tag == "docVar":
            text.add(node.attrib["val"])
        if tag in {"del", "moveFrom", "txbxContent"}:
            hidden.append("\n\n")
        for key, value in node.attrib.items():
            if _local(key) in {"author", "descr", "title", "instr", "tooltip", "name"}:
                text.add(value)
        part = {"tab": "\t", "br": "\n", "cr": "\n"}.get(tag, node.text or "")
        if tag in {"tab", "br", "cr"} or _local(tag) in {"t", "delText", "instrText"}:
            full.append(part)
            if display and tag in {"t", "tab", "br", "cr"}:
                shown.append(part)
            else:
                hidden.append(part)
        for child in node:
            visit(child, display)
        if _local(tag) in {"p", "del", "moveFrom", "txbxContent"}:
            hidden.append("\n\n")
        if _local(tag) == "p":
            full.append("\n\n")
            if display:
                shown.append("\n\n")

    visit(root, body)
    visible = "".join(shown).strip()
    other = "".join(hidden).strip()
    text.add(visible, visible=True)
    text.add(other)
    if other:
        whole = "".join(full).strip()
        if whole != other:
            text.add(whole, joined=True)


def _word(parts: dict[str, ET.Element], links: dict[str, dict[str, str]], text: Text) -> None:
    main = "word/document.xml"
    root = parts[main]
    if root.tag != "document" or root.find("body") is None:
        raise Refused()
    styles = _hidden_styles(parts.get("word/styles.xml"))
    for node in root.iter():
        if node.tag in {"footerReference", "headerReference"}:
            target = links[main][node.attrib["r:id"]]
            if parts[target].tag != ("hdr" if node.tag == "headerReference" else "ftr"):
                raise Refused()
        if node.tag in {"footnoteReference", "endnoteReference", "commentReference"}:
            if "word/" + node.tag.removesuffix("Reference") + "s.xml" not in parts:
                raise Refused()
    for name, part in parts.items():
        if name.endswith(".rels"):
            continue
        if name.startswith("word/") or part.tag in {"hdr", "ftr", "comments", "footnotes", "endnotes"}:
            _word_part(part, text, name == main, styles)


def read_office(data: bytes, suffix: str) -> Text:
    if data.startswith(_OLE):
        raise Refused(Reason.LOCKED if "EncryptedPackage".encode("utf-16le") in data
                      or "EncryptionInfo".encode("utf-16le") in data else Reason.DAMAGED)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        parts = _unpack(archive)
    links = _links(parts)
    text = Text()
    for name, root in parts.items():
        if (name.startswith("docProps/") or _local(root.tag) in {"coreProperties", "Properties"}
                or name.startswith("customXml/")):
            properties(root, text, name)
        _normalize(root, _WORD if suffix == ".docx" else _SHEET)
        for node in root.iter():
            if node.tag in {"documentProtection", "sheetProtection", "workbookProtection",
                            "fileSharing", "writeProtection"} and any(
                    "password" in k.lower() or "hash" in k.lower() for k in node.attrib):
                raise Refused(Reason.LOCKED)
    if suffix == ".docx":
        _word(parts, links, text)
    else:
        from local_call_assistant.live_help.spreadsheet import workbook
        workbook(parts, links, text)
    return text
