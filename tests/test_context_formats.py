"""Small, invented documents. Cross the real pipe and the real privacy boundary."""

import importlib.util
import io
import json
import sys
import time
import zipfile
from pathlib import Path

import pytest

from local_call_assistant.live_help import documents, office, package, reader
from local_call_assistant.live_help.rule import Held, Mode, call_scope, parse_rule

WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
SHEET = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CUE = "Password: invented"
OTHER = "Waldfarn"
SAFE = "<w:p><w:r><w:t>Grüne Häuser</w:t></w:r></w:p>"


def archive(parts: dict[str, str | bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as out:
        for name, value in parts.items():
            out.writestr(name, value)
    return stream.getvalue()


def word(extra: str = "", **parts: str) -> bytes:
    main = f'<w:document xmlns:w="{WORD}"><w:body>{SAFE}{extra}</w:body></w:document>'
    return archive({"word/document.xml": main, **parts})


def cell(value: str, column: str = "A") -> str:
    return f'<c r="{column}1" t="inlineStr"><is><t>{value}</t></is></c>'


def book(rows: str, *, hidden: str = "Veiled", cols: str = "", mac: int = 0,
         **parts: str) -> bytes:
    def sheet(data: str, columns: str = "") -> str:
        return f'<worksheet xmlns="{SHEET}">{columns}<sheetData>{data}</sheetData></worksheet>'

    return archive({
        "xl/workbook.xml": f"""<workbook xmlns="{SHEET}" xmlns:r="{REL}">
        <workbookPr date1904="{mac}"/><sheets>
        <sheet name="First" r:id="r1"/><sheet name="Second" r:id="r2" state="veryHidden"/>
        <sheet name="Third" r:id="r3"/></sheets></workbook>""",
        "xl/_rels/workbook.xml.rels": "<Relationships>" + "".join(
            f'<Relationship Id="r{i}" Target="worksheets/sheet{i}.xml"/>'
            for i in [3, 2, 1]) + "</Relationships>",
        "xl/worksheets/sheet1.xml": sheet(rows, cols),
        "xl/worksheets/sheet2.xml": sheet(f"<row>{cell(hidden)}</row>"),
        "xl/worksheets/sheet3.xml": sheet(f'<row>{cell("Äpfel")}{cell("Size", "B")}</row>'),
        **parts,
    })


def pdf(body: bytes = b"(Gr\\374ne H\\344user) Tj", *, note: str = "Veiled",
        title: str = "Unlisted", locked: bool = False, blank: int = 0) -> bytes:
    pypdf = pytest.importorskip("pypdf")
    from pypdf.annotations import Text
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject as N

    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject({N("/Type"): N("/Font"), N("/Subtype"): N("/Type1"),
                             N("/BaseFont"): N("/Helvetica"), N("/Encoding"): N("/WinAnsiEncoding")})
    page[N("/Resources")] = DictionaryObject({N("/Font"): DictionaryObject({N("/F1"): font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf " + body + b" ET")
    page[N("/Contents")] = writer._add_object(content)
    writer.add_annotation(0, Text(rect=(0, 0, 30, 30), text=note))
    writer.add_metadata({"/Title": title})
    for _ in range(blank):
        writer.add_blank_page(width=200, height=200)
    if locked:
        writer.encrypt("invented")
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


def context(path: Path, folder: bool = False):
    rule = parse_rule({"clients": [{"id": "fern", "names": [OTHER]}],
                       "sources": [{"id": "notes", "kind": "folder" if folder else "file",
                                    "path": str(path), "client": "mine"}]})
    return rule, call_scope(rule, "mine", {"notes"})


def read(folder: Path, suffix: str, data: bytes) -> reader.Reading:
    path = folder / ("project" + suffix)
    path.write_bytes(data)
    result = reader.read_file(*context(path), Mode.ASK, str(path))
    assert path.read_bytes() == data
    return result


def held(result: reader.Reading, reason: Held | documents.Reason) -> None:
    assert result.held_whole and result.held_back[0].held is reason
    assert "project" not in repr(result)


@pytest.mark.parametrize("part", ["header1", "footer1", "comments", "footnotes", "endnotes"])
def test_word_parts(tmp_path, part):
    hidden = f'<w:root xmlns:w="{WORD}"><w:p><w:r><w:t>Pass</w:t><w:t>word: invented</w:t></w:r></w:p></w:root>'
    held(read(tmp_path, ".docx", word(**{f"word/{part}.xml": hidden})), Held.CREDENTIALS)


@pytest.mark.parametrize("start,end", [("", ""), ("<w:del>", "</w:del>"),
                                       ("<w:txbxContent>", "</w:txbxContent>")])
def test_word_runs(tmp_path, start, end):
    body = "<w:p><w:r><w:t>Pass</w:t></w:r><w:r><w:t>word: invented</w:t></w:r></w:p>"
    held(read(tmp_path, ".docx", word(start + body + end)), Held.CREDENTIALS)


def test_word_hidden(tmp_path):
    extra = """<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>Veiled</w:t></w:r>
        <w:del><w:r><w:delText>Earlier</w:delText></w:r></w:del>
        <w:txbxContent><w:p><w:r><w:t>Aside</w:t></w:r></w:p></w:txbxContent></w:p>"""
    assert read(tmp_path, ".docx", word(extra)).passages == ("Grüne Häuser",)
    for value in ("Veiled", "Earlier", "Aside"):
        held(read(tmp_path, ".docx", word(extra.replace(value, CUE))), Held.CREDENTIALS)
    split = "<w:p><w:r><w:t>Wald</w:t></w:r><w:r><w:t>farn</w:t></w:r></w:p>"
    held(read(tmp_path, ".docx", word(split)), Held.OTHER_CLIENT)


@pytest.mark.parametrize("suffix", [".docx", ".xlsx"])
def test_properties(tmp_path, suffix):
    parts = {"docProps/core.xml": f"<properties><title>{OTHER}</title></properties>"}
    data = word(**parts) if suffix == ".docx" else book("", **parts)
    held(read(tmp_path, suffix, data), Held.OTHER_CLIENT)


def test_sheet_order_and_visibility(tmp_path):
    cols = '<cols><col min="2" max="2" hidden="1"/></cols>'
    rows = (f'<row>{cell("Name")}{cell("Invisible", "B")}{cell("When", "C")}</row>'
            f'<row hidden="1">{cell("Folded")}</row>')
    data = book(rows, cols=cols, **{"xl/comments1.xml": "<comments><text>Aside</text></comments>"})
    assert read(tmp_path, ".xlsx", data).passages == ("Name\tWhen", "Äpfel\tSize")
    for value in ("Folded", "Invisible"):
        held(read(tmp_path, ".xlsx", book(rows.replace(value, CUE), cols=cols)), Held.CREDENTIALS)
    held(read(tmp_path, ".xlsx", book(rows, hidden=CUE)), Held.CREDENTIALS)
    comment = "<comments><comment><text><r><t>Pass</t></r><r><t>word: invented</t></r></text></comment></comments>"
    held(read(tmp_path, ".xlsx", book(rows, **{"xl/comments1.xml": comment})), Held.CREDENTIALS)


@pytest.mark.parametrize("mac,expected", [(0, "1900-03-01"), (1, "1904-03-02")])
def test_dates_and_tables(tmp_path, mac, expected):
    styles = """<styleSheet><numFmts><numFmt numFmtId="165" formatCode="dd.mm.yyyy hh:mm"/>
        </numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="165"/>
        </cellXfs></styleSheet>"""
    rows = ('<row><c t="s"><v>0</v></c><c t="str"><v>Ort</v></c><c t="s"><v>1</v></c></row>'
            + '<row><c s="1"><v>61</v></c><c t="str"><v>Garten</v></c><c s="2"><f>StoredOnly()</f><v>61.5</v></c></row>' * 80)
    strings = "<sst><si><t>Von</t></si><si><r><t>B</t></r><r><t>is</t></r></si></sst>"
    data = book(rows, mac=mac, **{"xl/styles.xml": styles, "xl/sharedStrings.xml": strings})
    passages = read(tmp_path, ".xlsx", data).passages
    assert len(passages) >= 3 and passages[-1] == "Äpfel\tSize"
    for passage in passages[:-1]:
        assert passage.startswith("Von\tOrt\tBis\n")
        assert set(passage.splitlines()[1:]) == {f"{expected}\tGarten\t{expected} 12:00:00"}


def test_pdf_mixed(tmp_path):
    path = tmp_path / "orchard.pdf"
    path.write_bytes(pdf(blank=2))
    made = package.build(*context(path))
    assert made.documents[0].passages == ("Grüne Häuser",)
    assert made.review()["documents"][0]["missing_pages"] == 2
    index = made.start()
    try:
        assert package.search(made, index, "Häuser")
        assert not package.search(made, index, "Veiled Unlisted")
    finally:
        index.close()


def test_pdf_checks(tmp_path):
    held(read(tmp_path, ".pdf", pdf(note=CUE)), Held.CREDENTIALS)
    held(read(tmp_path, ".pdf", pdf(title=OTHER)), Held.OTHER_CLIENT)
    held(read(tmp_path, ".pdf", pdf(b"[(Pass) -650 (word: invented)] TJ")), Held.CREDENTIALS)
    held(read(tmp_path, ".pdf", pdf(b"(Wald) Tj 0 -25 Td (farn) Tj")), Held.OTHER_CLIENT)
    held(read(tmp_path, ".pdf", pdf(b"")), documents.Reason.SCAN)
    held(read(tmp_path, ".pdf", pdf(locked=True)), documents.Reason.LOCKED)


def test_without_library(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "_COMMAND", (sys.executable, "-B", "-P", "-c",
        "import sys; sys.modules['pypdf'] = None; "
        "from local_call_assistant.live_help.document_worker import main; main()"))
    held(read(tmp_path, ".pdf", b"%PDF-"), documents.Reason.NO_PDF)
    assert read(tmp_path, ".docx", word()).passages == ("Grüne Häuser",)


def test_unsupported_and_damaged(tmp_path):
    for suffix in documents.FORMATS:
        no_pdf = suffix == ".pdf" and importlib.util.find_spec("pypdf") is None
        held(read(tmp_path, suffix, b"damaged"),
             documents.Reason.NO_PDF if no_pdf else Held.UNREADABLE)
    for suffix, reason in [(".doc", documents.Reason.WORD), (".xls", documents.Reason.EXCEL),
                           (".pptx", documents.Reason.SLIDES)]:
        held(read(tmp_path, suffix, b"text"), reason)
    held(read(tmp_path, ".docx", word(**{"word/footer1.xml": "<broken"})), Held.UNREADABLE)
    held(read(tmp_path, ".xlsx", book('<row><c t="s"><f>1+2</f><v>broken</v></c></row>')), Held.UNREADABLE)
    held(read(tmp_path, ".docx", word(**{"word/settings.xml":
         '<settings><documentProtection hash="unavailable"/></settings>'})), documents.Reason.LOCKED)


def test_entity_declarations(tmp_path):
    bomb = '<!DOCTYPE x [<!ENTITY a "ha"><!ENTITY b "&a;&a;&a;&a;">]><x>&b;</x>'
    for encoding in ("utf-8", "utf-16"):
        data = word(**{"docProps/core.xml": bomb.encode(encoding)})
        held(read(tmp_path, ".docx", data), Held.UNREADABLE)


def test_limits(tmp_path, monkeypatch):
    held(read(tmp_path, ".docx", word(SAFE.replace("Grüne Häuser", "a" * documents.MAX_CHARS))), Held.TOO_LARGE)
    held(read(tmp_path, ".docx", word(**{f"media/{i}": "" for i in range(2000)})), Held.TOO_LARGE)
    monkeypatch.setattr(office, "MAX_UNPACKED", 100000)
    bomb = word(**{"word/media/image.bin": "a" * 150000})
    assert len(bomb) < 1000
    with pytest.raises(documents.Refused) as failure:
        office.read_office(bomb, ".docx")
    assert failure.value.reason is documents.Reason.LARGE


@pytest.mark.parametrize("code", ["import time; time.sleep(60)", "import os; os._exit(7)"])
def test_failed_worker_costs_only_one_file(tmp_path, monkeypatch, code):
    (tmp_path / "early.docx").write_bytes(word())
    (tmp_path / "later.txt").write_text("Orchard")
    monkeypatch.setattr(documents, "_COMMAND", (sys.executable, "-c", code))
    monkeypatch.setattr(documents, "TIMEOUT", .3)
    start = time.monotonic()
    made = package.build(*context(tmp_path, folder=True))
    assert time.monotonic() - start < 5
    assert made.review()["held_reasons"] == {Held.UNREADABLE.value: 1}
    assert "early" not in json.dumps(made.review())
    assert made.documents[0].passages == ("Orchard",)


def test_understated_zip_size(monkeypatch):
    # Both headers claim a tiny entry. Counting ZipInfo.file_size alone misses it.
    monkeypatch.setattr(office, "MAX_UNPACKED", 100000)
    actual = 160000
    bomb = word(**{"word/media/image.bin": "a" * actual})
    size = actual.to_bytes(4, "little")
    assert bomb.count(size) == 2
    with pytest.raises(documents.Refused) as failure:
        office.read_office(bomb.replace(size, (40).to_bytes(4, "little")), ".docx")
    assert failure.value.reason is documents.Reason.LARGE


def test_missing_part(tmp_path):
    links = '<Relationships><Relationship Id="r2" Target="footer1.xml"/></Relationships>'
    data = word(**{"word/_rels/document.xml.rels": links})
    held(read(tmp_path, ".docx", data), Held.UNREADABLE)


def test_one_column_and_hidden_style(tmp_path):
    rows = f'<row>{cell("Fruit")}</row>' + f'<row>{cell("Green apple")}</row>' * 150
    passages = read(tmp_path, ".xlsx", book(rows)).passages
    assert len(passages) >= 3
    assert all(p.startswith("Fruit\nGreen apple") for p in passages[:-1])
    styles = f"""<w:styles xmlns:w="{WORD}"><w:style w:styleId="Aside"><w:rPr>
        <w:vanish/></w:rPr></w:style></w:styles>"""
    extra = '<w:p><w:r><w:rPr><w:rStyle w:val="Aside"/></w:rPr><w:t>Maple</w:t></w:r></w:p>'
    parts = {"word/styles.xml": styles}
    assert read(tmp_path, ".docx", word(extra, **parts)).passages == ("Grüne Häuser",)
    held(read(tmp_path, ".docx", word(extra.replace("Maple", OTHER), **parts)), Held.OTHER_CLIENT)


def test_document_byte_limit(tmp_path, monkeypatch):
    data = word()
    monkeypatch.setattr(reader, "MAX_FILE_BYTES", 10)
    monkeypatch.setattr(documents, "MAX_BYTES", len(data))
    assert read(tmp_path, ".docx", data).passages == ("Grüne Häuser",)
    held(read(tmp_path, ".txt", b"a" * 11), Held.TOO_LARGE)
    held(read(tmp_path, ".docx", data + b"x"), Held.TOO_LARGE)


def test_hidden_reason_in_folder_review(tmp_path):
    footer = f'<w:ftr xmlns:w="{WORD}"><w:p><w:r><w:t>{OTHER}</w:t></w:r></w:p></w:ftr>'
    (tmp_path / "orchard.docx").write_bytes(word(**{"word/footer1.xml": footer}))
    (tmp_path / "tree.xlsx").write_bytes(book("", hidden=CUE))
    (tmp_path / "season.docx").write_bytes(word())
    made = package.build(*context(tmp_path, folder=True))
    review = made.review()
    assert review["held_reasons"] == {Held.OTHER_CLIENT.value: 1, Held.CREDENTIALS.value: 1}
    assert all(name not in json.dumps(review) for name in ("orchard", "tree", CUE, OTHER))
    assert len(made.documents) == 1 and made.documents[0].where == "season.docx"


def test_reader_limits_before_parsing(tmp_path, monkeypatch):
    # Simulate the audit event, without opening a socket. The real worker installs
    # the hook and resource limit before giving this parser the file's bytes.
    code = """
import sys
from local_call_assistant.live_help import document_worker, office, documents
def check(data, suffix):
    if sys.platform != 'win32':
        import resource
        assert resource.getrlimit(resource.RLIMIT_AS) == (512 * 1024**2,) * 2
    assert sys.argv == ['-c', '.docx'] and data == b'invented'
    try:
        sys.audit('socket.connect', None, None)
    except PermissionError:
        return documents.Text(visible=['Limited'])
    raise AssertionError
office.read_office = check
document_worker.main()
"""
    monkeypatch.setattr(documents, "_COMMAND", (sys.executable, "-B", "-P", "-c", code))
    assert read(tmp_path, ".docx", b"invented").passages == ("Limited",)


def test_multiple_readings(tmp_path):
    protected = "<w:p><w:r><w:t>Pass</w:t></w:r><w:del><w:r><w:delText>old</w:delText></w:r></w:del>"
    protected += "<w:r><w:t>word: invented</w:t></w:r></w:p>"
    held(read(tmp_path, ".docx", word(protected)), Held.CREDENTIALS)
    hidden = '<row hidden="1">' + cell("Pass_x0077_ord: invented") + '</row>'
    held(read(tmp_path, ".xlsx", book(hidden)), Held.CREDENTIALS)


WEAK = "aB3dE5gH7jK9mN2pQ4sT6vW8"
STAMP = "D:20120221124508Z"
IDENTIFIER = "0123456789abcdef" * 2


def edited_pdf(edit, body=b"(Orchard) Tj"):
    pypdf = pytest.importorskip("pypdf")
    writer = pypdf.PdfWriter(clone_from=io.BytesIO(pdf(body)))
    edit(writer, writer.pages[0], pypdf.generic)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def test_pdf_technical_metadata(tmp_path):
    def edit(writer, page, g):
        writer.add_metadata({"/Producer": "Typesetter 1.2", "/CreationDate": STAMP,
                             "/ModDate": "D:20120221124508+01'00'", "/Trapped": "False",
                             "/ContentTypeId": "0x" + IDENTIFIER})
        meta = g.DecodedStreamObject()
        meta.set_data(f'''<x xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/"
            xmpMM:DocumentID="uuid:01234567-89ab-cdef-0123-456789abcdef">
            <xmpMM:InstanceID>xmp.iid:{IDENTIFIER}</xmpMM:InstanceID></x>'''.encode())
        writer.root_object[g.NameObject("/Metadata")] = writer._add_object(meta)

    data = edited_pdf(edit)
    assert read(tmp_path, ".pdf", data).passages == ("Orchard",)
    check = " ".join(documents.extract(data, ".pdf").private)
    assert "Typesetter" in check and IDENTIFIER not in check and STAMP not in check
    held(read(tmp_path, ".pdf", pdf(title=STAMP)), Held.FINANCE)


@pytest.mark.parametrize("suffix", [".docx", ".xlsx"])
def test_office_technical_metadata(tmp_path, suffix):
    parts = {
        "docProps/core.xml": "<coreProperties><created>2012-02-21T12:45:08Z</created></coreProperties>",
        "docProps/app.xml": "<Properties><Pages>10</Pages><Words>4350</Words>"
                             "<Application>Office</Application><AppVersion>16.0000</AppVersion></Properties>",
        "docProps/custom.xml": f'<Properties><property name="ContentTypeId"><id>0x{IDENTIFIER}</id>'
                               '</property></Properties>',
    }
    data = word(**parts) if suffix == ".docx" else book("", **parts)
    assert read(tmp_path, suffix, data).passages
    check = " ".join(documents.extract(data, suffix).private)
    assert "Office" in check and all(x not in check for x in ("2012-", "4350", "16.0000", IDENTIFIER))
    parts["docProps/custom.xml"] = f'<Properties><property name="Memo"><value>{CUE}</value></property></Properties>'
    held(read(tmp_path, suffix, word(**parts) if suffix == ".docx" else book("", **parts)), Held.CREDENTIALS)


def test_drawing_geometry(tmp_path):
    drawing = '<w:drawing><posOffset>20120221124508</posOffset><align>center</align><pctWidth>99</pctWidth></w:drawing>'
    assert read(tmp_path, ".docx", word(drawing)).passages == ("Grüne Häuser",)
    held(read(tmp_path, ".docx", word(drawing.replace("<align>", f'<align title="{OTHER}">'))), Held.OTHER_CLIENT)


def test_positioned_lines(tmp_path):
    body = b" 0 -15 Td ".join([b"(Quick) Tj", b"(brown) Tj", b"(fox) Tj", b"(jumps2) Tj"] * 110)
    result = read(tmp_path, ".pdf", pdf(body))
    assert len(result.passages) == 1 and len(result.passages[0].splitlines()) == 440
    held(read(tmp_path, ".pdf", pdf(b"(Pass) Tj 0 -15 Td (word: invented) Tj")), Held.CREDENTIALS)
    held(read(tmp_path, ".pdf", pdf(b"(no-) Tj 0 -15 Td (calls) Tj")), Held.NO_CALLS_TAG)


def test_weak_visible(tmp_path):
    result = read(tmp_path, ".docx", word(SAFE.replace("Grüne Häuser", WEAK)))
    assert result.passages == ("Grüne Häuser",)
    assert [h.held for h in result.held_back] == [Held.CREDENTIALS]


def test_weak_hidden(tmp_path):
    assert read(tmp_path, ".xlsx", book("", hidden=WEAK)).passages == ("Äpfel\tSize",)
    for value, reason in [(CUE, Held.CREDENTIALS), (OTHER, Held.OTHER_CLIENT), ("salary", Held.FINANCE),
                          ("hospital", Held.HEALTH), ("no-calls", Held.NO_CALLS_TAG),
                          ("type: call-note", Held.INBOX)]:
        held(read(tmp_path, ".xlsx", book("", hidden=WEAK + "\n" + value)), reason)


def test_pdf_bad_page(tmp_path):
    def edit(writer, page, g):
        bad = writer.add_blank_page(width=200, height=200)
        font = g.DictionaryObject({g.NameObject("/Subtype"): g.NameObject("/Type1"),
                                    g.NameObject("/Encoding"): g.DictionaryObject({
                                        g.NameObject("/Differences"): g.NumberObject(123)})})
        bad[g.NameObject("/Resources")] = g.DictionaryObject({
            g.NameObject("/Font"): g.DictionaryObject({g.NameObject("/F1"): font})})
        content = g.DecodedStreamObject()
        content.set_data(b"BT /F1 12 Tf (Unreadable) Tj ET")
        bad[g.NameObject("/Contents")] = writer._add_object(content)

    result = read(tmp_path, ".pdf", edited_pdf(edit))
    assert result.passages == ("Orchard",) and result.missing_pages == 1


def test_scan_and_mixed_text(tmp_path):
    def edit(writer, page, g):
        image = g.DecodedStreamObject()
        image.set_data(b"\xff")
        for key, value in {"/Subtype": "/Image", "/ColorSpace": "/DeviceGray",
                           "/Width": 1, "/Height": 1, "/BitsPerComponent": 8}.items():
            image[g.NameObject(key)] = g.NameObject(value) if isinstance(value, str) else g.NumberObject(value)
        page["/Resources"][g.NameObject("/XObject")] = g.DictionaryObject({
            g.NameObject("/I"): writer._add_object(image)})

    scan = b"ET /I Do BT /F1 12 Tf 3 Tr (Orchard) Tj"
    assert read(tmp_path, ".pdf", edited_pdf(edit, scan)).passages == ("Orchard",)
    mixed = scan + b" 0 Tr (Apple) Tj"
    assert read(tmp_path, ".pdf", edited_pdf(edit, mixed)).passages == ("Apple",)
    held(read(tmp_path, ".pdf", edited_pdf(edit, mixed.replace(b"Orchard", b"Waldfarn"))), Held.OTHER_CLIENT)
    held(read(tmp_path, ".pdf", edited_pdf(edit, scan.replace(b"Orchard", CUE.encode()))), Held.CREDENTIALS)


@pytest.mark.parametrize("on", [True, False])
def test_pdf_layers(tmp_path, on):
    def edit(writer, page, g):
        n = g.NameObject
        layer = writer._add_object(g.DictionaryObject({n("/Type"): n("/OCG"), n("/Name"): g.TextStringObject("Grid")}))
        page["/Resources"][n("/Properties")] = g.DictionaryObject({n("/Grid"): layer})
        config = g.DictionaryObject({n("/BaseState"): n("/ON"), n("/OFF"): g.ArrayObject([] if on else [layer])})
        writer.root_object[n("/OCProperties")] = g.DictionaryObject({
            n("/OCGs"): g.ArrayObject([layer]), n("/D"): config})

    result = read(tmp_path, ".pdf", edited_pdf(edit, b"/OC /Grid BDC (Apple) Tj EMC"))
    if on:
        assert result.passages == ("Apple",)
    else:
        assert result.held_whole and result.held_back[0].held.value == "This PDF has hidden layers."


def test_unsaved_formula(tmp_path):
    path = tmp_path / "orchard.xlsx"
    rows = f'<row>{cell("Fruit")}<c><f>1+2</f><v/></c>{cell("Garden", "C")}<c><f>3+4</f></c></row>'
    path.write_bytes(book(rows))
    made = package.build(*context(path))
    assert documents.extract(path.read_bytes(), ".xlsx").visible[0] == "Fruit\t\tGarden\t"
    assert made.documents[0].passages == ("Fruit\t\tGarden", "Äpfel\tSize")
    assert made.review()["documents"][0]["missing_results"] == 2
    held(read(tmp_path, ".xlsx", book(rows.replace("1+2", CUE))), Held.CREDENTIALS)


def test_form_font(tmp_path):
    def edit(writer, page, g):
        font = g.DecodedStreamObject()
        font.set_data(b"true")
        mapping = g.DecodedStreamObject()
        mapping.set_data(b"begincmap endcmap")
        note = page["/Annots"][0].get_object()
        note[g.NameObject("/DR")] = g.DictionaryObject({
            g.NameObject("/Font"): g.DictionaryObject({
                g.NameObject("/F1"): g.DictionaryObject({
                    g.NameObject("/Type"): g.NameObject("/Font"),
                    g.NameObject("/ToUnicode"): writer._add_object(mapping),
                    g.NameObject("/FontDescriptor"): g.DictionaryObject({
                        g.NameObject("/Type"): g.NameObject("/FontDescriptor"),
                        g.NameObject("/FontFile2"): writer._add_object(font)})})})})

    assert read(tmp_path, ".pdf", edited_pdf(edit)).passages == ("Orchard",)


def test_worker_limits_failure_before_input(monkeypatch):
    from local_call_assistant.live_help import document_worker

    def fail():
        raise OSError("no limits")

    source, sink = io.BytesIO(b"unread"), io.BytesIO()
    with monkeypatch.context() as patch:
        patch.setattr(document_worker, "_limits", fail)
        patch.setattr(sys, "stdin", io.TextIOWrapper(source))
        patch.setattr(sys, "stdout", io.TextIOWrapper(sink))
        document_worker.main()
        assert source.tell() == 0 and json.loads(sink.getvalue()) == "DAMAGED"


def test_windows_worker_job(monkeypatch):
    import ctypes
    from unittest.mock import Mock

    from local_call_assistant.capture import windows_job
    from local_call_assistant.live_help import document_worker

    kernel = Mock()
    kernel.CreateJobObjectW.return_value = 41
    kernel.GetCurrentProcess.return_value = -1
    close = Mock()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: kernel, raising=False)
    monkeypatch.setattr(windows_job, "close", close)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "win32")
        document_worker._limits()
        kernel.AssignProcessToJobObject.return_value = False
        with pytest.raises(documents.Refused):
            document_worker._limits()
    handle, kind, info, size = kernel.SetInformationJobObject.call_args.args
    limits = ctypes.cast(info, ctypes.POINTER(windows_job._Limits)).contents
    assert handle.value == 41 and kind == windows_job.EXTENDED_LIMIT_INFORMATION
    assert size == ctypes.sizeof(limits) and limits.basic.flags == 0x108
    assert limits.basic.processes == 1 and limits.memory_limits_and_peaks[0] == documents.MEMORY
    assert kernel.AssignProcessToJobObject.call_args.args[1].value == ctypes.c_void_p(-1).value
    assert close.call_count == 2


def test_joined_only_split_checks(tmp_path):
    # The normal readings have ordinary fragments. Removing the
    # layout gaps would invent health and finance matches.
    for left, right in [("hos", "pital"), ("sal", "ary")]:
        body = f"({left}) Tj 0 -15 Td ({right}) Tj".encode()
        assert read(tmp_path, ".pdf", pdf(body)).passages == (left + "\n" + right,)
    hidden = "<w:r><w:rPr><w:vanish/></w:rPr><w:t>{}</w:t></w:r>"
    paragraph = "<w:p><w:r><w:t>{}</w:t></w:r>" + hidden + "</w:p>"
    assert read(tmp_path, ".docx", word(paragraph.format("hos", "pital"))).passages == ("Grüne Häuser", "hos")
    held(read(tmp_path, ".docx", word(paragraph.format("Wald", "farn"))), Held.OTHER_CLIENT)


def test_fake_technical_fields(tmp_path):
    with_counts = word(**{"docProps/app.xml": "<Properties><Words>20120221124508</Words></Properties>"})
    assert read(tmp_path, ".docx", with_counts).passages == ("Grüne Häuser",)

    def edit(writer, page, g):
        writer.add_metadata({"/CreationDate": "D:20260101 " + OTHER})
    held(read(tmp_path, ".pdf", edited_pdf(edit)), Held.OTHER_CLIENT)
    for name, value in [("Pages", "12 " + CUE), ("Words", "2 " + OTHER), ("Title", STAMP)]:
        data = word(**{"docProps/app.xml": f"<Properties><{name}>{value}</{name}></Properties>"})
        assert read(tmp_path, ".docx", data).held_whole
