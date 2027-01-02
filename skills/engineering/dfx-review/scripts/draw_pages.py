"""Draws the PDFs from the layout that lay_out_pages.py printed, and prints what it made as JSON.

    python3 draw_pages.py check
    python3 draw_pages.py marked <folder> <drawing.pdf> --font <font.ttf> --bold <bold.ttf>
    python3 draw_pages.py report <folder> --font <font.ttf> --bold <bold.ttf>

check   tells whether pypdf and reportlab are here: {"ready": true}, or the error below
marked  draws marked.pdf: a copy of each sheet of the drawing with the comments on top
report  draws report.pdf, which shows original-*.png and marked-*.png: pictures of every sheet of both

The folder holds layout.json, and the PDF is written there and nowhere else. The fonts are the ones given to
lay_out_pages.py.

Output of the last two:
    file      the PDF
    pages     how many pages it has
    left_out  sentences about what a sheet held and its copy doesn't: attached files, 3D models, sound and video.
              At most 20, and then how many more

This is the one script of the skill that needs more than Python's own library: pypdf and reportlab, when they are
already here. It installs nothing. Without them, and for input that can't be used, it prints {"error": reason} and
exits 1.
"""

import os
import sys

# No module comes from the folder this runs in: a file called pypdf.py may have arrived with the drawing. The first
# entry is this script's own folder.
sys.path[1:] = [entry for entry in sys.path[1:] if entry and os.path.realpath(entry) != os.path.realpath(os.getcwd())]
sys.dont_write_bytecode = True  # leave no __pycache__ in the skill's folder

import io  # noqa: E402
import json  # noqa: E402

from common import MOST_SHEETS, InputError, read_file, run  # noqa: E402

try:
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.generic import ArrayObject, NameObject
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    MISSING = None
except ImportError as error:
    MISSING = f"{error.name or error} isn't here"

LARGEST_LAYOUT = 50 * 1024 * 1024  # bytes
MOST_LEFT_OUT = 20

# What is copied of a page, of a note on it, and of the list that tells which layers are on. The rest, such as
# attached files and scripts, stays behind.
OF_A_PAGE = {"/Type", "/Contents", "/Resources", "/MediaBox", "/Rotate", "/UserUnit", "/Group", "/Annots"}
OF_A_NOTE = {
    "/Type", "/Subtype", "/Rect", "/F", "/AP", "/AS", "/Contents", "/Border", "/BS", "/BE", "/C", "/IC", "/CA", "/ca", "/RD",
    "/DA", "/DS", "/Q", "/L", "/LE", "/CL", "/Vertices", "/InkList", "/QuadPoints", "/Name", "/OC",
}  # fmt: skip
OF_THE_LAYERS = {  # /AS starts nothing: it turns layers on or off for the screen and the printer
    "/OCGs", "/D", "/BaseState", "/ON", "/OFF", "/Type", "/Name", "/Intent",
    "/AS", "/Event", "/Category", "/Usage", "/View", "/ViewState", "/Print", "/PrintState", "/Export", "/ExportState",
}  # fmt: skip
ACTIVE = {
    "/FileAttachment": "an attached file", "/3D": "a 3D model", "/Projection": "a 3D model", "/RichMedia": "rich media",
    "/Screen": "a video or other media", "/Movie": "a video", "/Sound": "a sound",
}  # fmt: skip


def clean(sheet, number):
    """Takes everything off a page that could start or carry something. Returns what an engineer may miss."""
    for key in sheet.keys() - OF_A_PAGE:
        del sheet[key]
    kept, left_out = ArrayObject(), []
    for entry in sheet["/Annots"] if "/Annots" in sheet else ():
        note = entry.get_object()
        kind = str(note["/Subtype"]) if "/Subtype" in note else ""  # [] also follows a reference
        if kind in ACTIVE:
            left_out.append(f"{ACTIVE[kind]} on sheet {number}{where(sheet, note)}")
        elif kind != "/Popup":  # the window of another note, which a sheet doesn't show
            for key in note.keys() - OF_A_NOTE:
                del note[key]
            kept.append(entry)
    sheet[NameObject("/Annots")] = kept
    return left_out


def clean_layers(layers):
    """Keeps of the list of layers only what tells which are on. Without it, every layer of the copy would show."""
    found, seen = [layers], {}
    while found:
        entry = found.pop().get_object()
        if isinstance(entry, (dict, list)) and id(entry) not in seen:
            seen[id(entry)] = entry
            for key in entry.keys() - OF_THE_LAYERS if isinstance(entry, dict) else ():
                del entry[key]
            found += entry.values() if isinstance(entry, dict) else entry
    return layers


def where(sheet, note):
    """Where a note is on the sheet as it is shown, in the words of check_pages.py."""
    try:
        x1, y1, x2, y2 = (float(number) for number in note["/Rect"])
    except (KeyError, TypeError, ValueError):
        return ""
    box = sheet.mediabox
    across = ((x1 + x2) / 2 - float(box.left)) / float(box.width)
    down = (float(box.top) - (y1 + y2) / 2) / float(box.height)
    for _ in range(sheet.rotation % 360 // 90):
        across, down = 1 - down, across
    return f", {100 * across:.0f}% from the left and {100 * down:.0f}% from the top"


def draw_parts(pen, parts, height, pictures):
    """Draws one page's list. The layout counts down from the top, a PDF counts up from the bottom."""
    for part in parts:
        pen.saveState()
        if "colour" in part:
            pen.setFillColor(part["colour"])
            pen.setStrokeColor(part["colour"])
        pen.setLineWidth(part.get("width", 0))
        if "mark" in part:
            left, top, right, bottom = part["mark"]
            pen.setFillAlpha(0.15)
            pen.rect(left, height - bottom, right - left, bottom - top, stroke=0, fill=1)
        elif "line" in part:
            x, y, to_x, to_y = part["line"]
            pen.line(x, height - y, to_x, height - to_y)
        elif "box" in part:
            left, top, right, bottom = part["box"]
            pen.setFillColor("#FFFFFF")
            pen.rect(left, height - bottom, right - left, bottom - top, stroke=1, fill=1)
        elif "disc" in part:
            x, y, radius = part["disc"]
            pen.circle(x, height - y, radius, stroke=0, fill=1)
        elif "text" in part:
            pen.setFont("bold" if part["bold"] else "plain", part["size"])
            pen.drawString(part["at"][0], height - part["at"][1], part["text"])
        elif "picture" in part:
            left, top, right, bottom = part["to"]
            x1, y1, x2, y2 = part["crop"]
            wide, high = (right - left) / (x2 - x1), (bottom - top) / (y2 - y1)
            frame = pen.beginPath()
            frame.rect(left, height - bottom, right - left, bottom - top)
            pen.clipPath(frame, stroke=0, fill=0)
            picture = pictures["marked" if part["marked"] else "original"][part["picture"] - 1]
            pen.drawImage(picture, left - x1 * wide, height - top + y1 * high - high, wide, high)
        pen.restoreState()


def read_drawing(path, many):
    """The sheets of the drawing and its list of layers, ready to copy, and what was taken off the sheets."""
    drawing = PdfReader(io.BytesIO(read_file(path)))
    sheets, left_out = drawing.pages, []
    if len(sheets) != many:
        raise InputError(f"{path} has {len(sheets)} pages, and the layout has {many} sheets")
    for number, sheet in enumerate(sheets, 1):
        left_out += clean(sheet, number)
    if len(left_out) > MOST_LEFT_OUT:
        left_out[MOST_LEFT_OUT:] = [f"{len(left_out) - MOST_LEFT_OUT} more like these"]
    catalog = drawing.trailer["/Root"]
    return sheets, clean_layers(catalog["/OCProperties"]) if "/OCProperties" in catalog else None, left_out


def draw_all(pages, sheets, layers, pictures):
    """A PDF with every page of the layout, those of a sheet on top of its copy."""
    made, drawn, copies = PdfWriter(), io.BytesIO(), {}
    for number, sheet in enumerate(sheets, 1):
        copies[number] = made.add_page(sheet)
        copies[number].cropbox = copies[number].mediabox
    if layers:
        made._root_object[NameObject("/OCProperties")] = layers.clone(made)
    pen = canvas.Canvas(drawn)
    for page in pages:
        wide, high = page["width"], page["height"]
        if sheet := copies.get(page.get("sheet")):  # a turned sheet is as wide as its page is high
            wide, high = (sheet.mediabox.width, sheet.mediabox.height)[:: -1 if sheet.rotation % 180 else 1]
        pen.setPageSize((wide, high))
        pen.scale(float(wide) / page["width"], float(high) / page["height"])
        draw_parts(pen, page["draw"], page["height"], pictures)
        pen.showPage()
    pen.save()
    for page, drawn_page in zip(pages, PdfReader(drawn).pages):
        if sheet := copies.get(page.get("sheet")):
            box, turned = sheet.mediabox, sheet.rotation % 360
            x = box.right if turned in (90, 180) else box.left
            y = box.top if turned in (180, 270) else box.bottom
            sheet.merge_transformed_page(drawn_page, Transformation().rotate(turned).translate(x, y))
        else:
            made.add_page(drawn_page)
    return made


def draw(what, folder, drawing, font, bold):
    if MISSING:
        raise InputError(f"{MISSING}, so the report and the marked-up drawing can't be made in this session")
    if what == "check":
        return {"ready": True}
    if what not in ("marked", "report") or not (folder and font and bold) or (what == "marked") != bool(drawing):
        raise InputError("wrong command: the comment at the top of this script gives the three that it knows")
    try:
        pages = json.loads(read_file(f"{folder}/layout.json", LARGEST_LAYOUT).decode("utf-8"))[what]
        many = sum("sheet" in page for page in pages)
    except (ValueError, KeyError, TypeError):
        raise InputError(f"{folder}/layout.json isn't a layout that lay_out_pages.py printed") from None
    for name, path in (("plain", font), ("bold", bold)):
        pdfmetrics.registerFont(TTFont(name, io.BytesIO(read_file(path))))
    sheets, layers, left_out, pictures = [], None, [], {"original": [], "marked": []}
    if what == "marked":
        sheets, layers, left_out = read_drawing(drawing, many)
    else:
        for name, found in pictures.items():
            paths = sorted(path for path in os.listdir(folder) if path.startswith(f"{name}-") and path.endswith(".png"))
            found += [ImageReader(io.BytesIO(read_file(f"{folder}/{path}"))) for path in paths[:MOST_SHEETS]]
            wanted = max((p["picture"] for page in pages for p in page["draw"] if "picture" in p), default=0)
            if len(found) < wanted:
                raise InputError(f"{folder} should hold a picture of each sheet: {name}-1.png and so on")
    made = draw_all(pages, sheets, layers, pictures)
    with open(f"{folder}/{what}.pdf", "wb") as file:
        made.write(file)
    return {"file": f"{folder}/{what}.pdf", "pages": len(made.pages), "left_out": left_out}


if __name__ == "__main__":
    run(draw, "Draw the PDFs from their layout.", ["font", "bold"], ["what", "folder", "drawing"])
