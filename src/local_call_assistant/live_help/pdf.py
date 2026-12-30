"""PDF page text and check-only metadata. Imported in the disposable worker."""

from __future__ import annotations

import io
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from local_call_assistant.live_help.documents import Reason, Refused, Text
from local_call_assistant.live_help.office import properties, technical, xml


class _Warnings(logging.Handler):
    # pypdf can recover from a damaged stream with a warning and partial text.
    failed = False
    in_page = False
    skip_page = False

    def emit(self, record: logging.LogRecord) -> None:
        # Cross-reference, object and other structural warnings are fatal,
        # even when pypdf happens to resolve the object during extraction.
        if self.in_page and record.name.startswith(("pypdf._cmap", "pypdf._font",
                                                    "pypdf._page", "pypdf._text_extraction")):
            self.skip_page = True
        else:
            self.failed = True

    @contextmanager
    def page(self) -> Iterator[None]:
        self.in_page = True
        self.skip_page = False
        try:
            yield
        finally:
            self.in_page = False


def _metadata(obj: Any, text: Text) -> None:
    if "/Metadata" in obj:
        properties(xml(obj["/Metadata"].get_data()), text, "xmp")


def _strings(value: Any, text: Text, page: Any, seen: set[int]) -> None:
    from pypdf.generic import NameObject, StreamObject

    obj = value.get_object()
    if obj is None or isinstance(obj, bytes):
        raise Refused()
    if id(obj) in seen:
        return
    seen.add(id(obj))
    if isinstance(obj, StreamObject):
        if obj.get("/Subtype") == "/Form" and page is not None:
            if "/Resources" not in obj:
                raise Refused()
            text.add(_extract(page, text, obj))
        elif obj.get("/Subtype") == "/XML":
            properties(xml(obj.get_data()), text, "xmp")
        elif obj.get("/Subtype") != "/Image":
            raise Refused()
    elif isinstance(obj, str) and not isinstance(obj, NameObject):
        text.add(obj)
    elif isinstance(obj, list):
        for item in obj:
            _strings(item, text, page, seen)
    elif isinstance(obj, dict):
        if obj.get("/Type") in {"/Page", "/Pages"}:
            return
        _metadata(obj, text)
        for key, item in obj.items():
            # URI strings are checked like any other text. Never execute an action,
            # read a script or open the referenced file.
            if key in {"/P", "/Dest", "/EF", "/FS", "/JS", "/Metadata"} and page is not None:
                continue
            if page is None or key in {"/CreationDate", "/M", "/ModDate"}:
                field = item.get_object()
                if isinstance(field, str) and technical("pdf", key[1:], field):
                    continue
            # Appearance resources contain binary font programs and character
            # maps. The text they encode is checked in the appearance itself.
            if ((obj.get("/Type") == "/FontDescriptor" and key in {"/FontFile", "/FontFile2", "/FontFile3"})
                    or (obj.get("/Type") == "/Font" and key == "/ToUnicode")):
                if not isinstance(item.get_object(), StreamObject):
                    raise Refused()
                continue
            if key in {"/Contents", "/T", "/Subj", "/TU", "/Title", "/Author"}:
                if not isinstance(item.get_object(), str):
                    raise Refused()
            _strings(item, text, page, seen)


def read_pdf(data: bytes) -> Text:
    try:
        import pypdf  # noqa: F401
    except ImportError:
        raise Refused(Reason.NO_PDF) from None

    warnings = _Warnings(logging.WARNING)
    logger = logging.getLogger("pypdf")
    logger.addHandler(warnings)
    try:
        return _read(data, warnings)
    finally:
        logger.removeHandler(warnings)


def _read(data: bytes, warnings: _Warnings) -> Text:
    from pypdf import PdfReader
    from pypdf.errors import DependencyError, FileNotDecryptedError

    try:
        pdf = PdfReader(io.BytesIO(data), strict=True)
    except (DependencyError, FileNotDecryptedError):
        raise Refused(Reason.LOCKED) from None
    if pdf.is_encrypted:
        raise Refused(Reason.LOCKED)
    text = Text()
    if "/Info" in pdf.trailer:
        info = pdf.trailer["/Info"]
        if not isinstance(info, dict):
            raise Refused()
        _strings(info, text, None, set())
    root = pdf.root_object
    if "/OCProperties" in root:
        _layers(root["/OCProperties"])
    _metadata(root, text)
    for page in pdf.pages:
        _metadata(page, text)
        with warnings.page():
            body = _page(page, text)
        if body and not warnings.skip_page:
            text.add(body, visible=True)
        else:
            text.missing += 1
        if warnings.failed:
            raise Refused()
    if warnings.failed or not len(pdf.pages):
        raise Refused()
    text.visible = ["\n\n".join(text.visible)]
    return text


def _page(page: Any, text: Text) -> str:
    if "/Annots" in page:
        annotations = page["/Annots"]
        if not isinstance(annotations, list):
            raise Refused()
        for item in annotations:
            if not isinstance(item.get_object(), dict):
                raise Refused()
            _strings(item, text, page, set())
    if "/Contents" not in page:
        return ""
    from pypdf.generic import StreamObject
    contents = page["/Contents"]
    streams = contents if isinstance(contents, list) else [contents]
    if any(not isinstance(item.get_object(), StreamObject) for item in streams):
        raise Refused()
    if not page.get("/Resources") and any(item.get_object().get_data().strip() for item in streams):
        raise Refused()
    return _extract(page, text).strip()


def _layers(properties: Any) -> None:
    config = properties["/D"]
    state = config["/BaseState"] if "/BaseState" in config else "/ON"
    if ("/OFF" in config and config["/OFF"]) or state not in {"/ON", "/OFF"}:
        raise Refused(Reason.LAYERS)
    if state == "/OFF":
        enabled = {id(item.get_object()) for item in config["/ON"]} if "/ON" in config else set()
        if any(id(item.get_object()) not in enabled for item in properties["/OCGs"]):
            raise Refused(Reason.LAYERS)
    if "/AS" in config:
        for item in config["/AS"]:
            entry = item.get_object()
            if entry["/Event"] != "/View":
                continue
            for ref in entry["/OCGs"] if "/OCGs" in entry else properties["/OCGs"]:
                layer = ref.get_object()
                if "/Usage" in layer and "/View" in layer["/Usage"]:
                    if layer["/Usage"]["/View"].get("/ViewState") == "/OFF":
                        raise Refused(Reason.LAYERS)


def _join(op: bytes, args: list) -> None:
    """Remove synthetic layout gaps without changing the source strings."""
    from pypdf.generic import ArrayObject

    if op == b"TJ":
        args[0] = ArrayObject(item for item in args[0] if isinstance(item, (bytes, str)))
    elif op in {b"Td", b"TD"}:
        args[:] = [0, 0]
    elif op == b"Tm":
        args[4:] = [0, 0]
    elif op == b"TL":
        args[:] = [0]


class _Rendering:
    """Track graphics state across q/Q and nested form invocations."""

    def __init__(self, source: Any, hidden: bool | None, joining: bool) -> None:
        self.resources = [source["/Resources"]]
        self.hidden = hidden
        self.joining = joining
        self.invisible = False
        self.modes: set[bool] = set()
        self.image = False
        self.saved: list[bool] = []
        self.forms: list[tuple[bool, int]] = []

    def before(self, op: bytes, args: list, *_: Any) -> None:
        if op == b"q":
            self.saved.append(self.invisible)
        elif op == b"Q":
            self.invisible = self.saved.pop()
        elif op == b"Tr":
            if args[0] not in range(7):
                raise Refused()
            self.invisible = args[0] == 3
        elif op == b"INLINE IMAGE":
            self.image = True
        elif op == b"Do":
            obj = self.resources[-1]["/XObject"][args[0]]
            self.image |= obj["/Subtype"] == "/Image"
            self.forms.append((self.invisible, len(self.saved)))
            self.resources.append(obj["/Resources"] if "/Resources" in obj else self.resources[-1])
        elif op in {b"TJ", b"Tj", b"'", b'"'}:
            strings = args[-1] if op == b"TJ" else [args[-1]]
            if any(isinstance(item, (bytes, str)) and item for item in strings):
                self.modes.add(self.invisible)
            if self.hidden is not None and self.hidden != self.invisible:
                from pypdf.generic import ArrayObject
                args[-1] = ArrayObject() if op == b"TJ" else b""
        if self.joining:
            _join(op, args)

    def after(self, op: bytes, *_: Any) -> None:
        if op == b"Do":
            self.invisible, depth = self.forms.pop()
            if len(self.saved) != depth:
                raise Refused()
            self.resources.pop()

    @staticmethod
    def check_font(piece: str, cm: list, tm: list, font: Any, size: float) -> None:
        if piece.strip() and font is None:
            raise Refused()

    def read(self, page: Any, form: Any) -> str:
        visitors = dict(visitor_operand_before=self.before, visitor_operand_after=self.after,
                        visitor_text=self.check_font)
        result = page.extract_text(**visitors) if form is None else page.extract_xform_text(form, **visitors)
        if "\ufffd" in result:
            raise Refused()
        return result.replace("\n", "") if self.joining else result


def _extract(page: Any, text: Text, form: Any = None) -> str:
    """Keep render-mode 3 separate unless it is the only text on a scan."""
    source = page if form is None else form

    def checked(rendering: _Rendering) -> str:
        normal = rendering.read(page, form)
        joined = _Rendering(source, rendering.hidden, joining=True).read(page, form)
        if joined != normal:
            text.add(joined, joined=True)
        return normal

    original = _Rendering(source, hidden=None, joining=False)
    all_text = checked(original)
    if True not in original.modes or (original.image and original.modes == {True} and form is None):
        return all_text
    if original.modes == {True}:
        text.add(all_text)
        return ""
    text.add(all_text, joined=True)
    text.add(checked(_Rendering(source, hidden=True, joining=False)))
    return checked(_Rendering(source, hidden=False, joining=False))
