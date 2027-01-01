# The report and the marked-up drawing

`lay_out_pages.py` decides where every comment, line, crop and text goes. You draw that, and `check_pages.py` compares the finished pages with it. Then you look.

## The tools

| Job | Known to work |
|---|---|
| Turn PDF pages into pictures | `pdftoppm`, from poppler |
| Draw on the drawing's own page, and make new pages | Python with `pypdf` and `reportlab` |
| A TrueType font, regular and bold | DejaVu Sans. Any other will do: a symbol it lacks is written in words |

```sh
command -v pdftoppm
python3 -c 'import pypdf, reportlab'
fc-list | grep -i -E 'dejavusans(-bold)?\.ttf'
```

On Windows the fonts are in `C:\Windows\Fonts`, such as `arial.ttf` and `arialbd.ttf`, and on a Mac in `/System/Library/Fonts/Supplemental`. Another tool can take a job when it is already here and does the whole of it: the picture files have to be grey PGM files, 1600 pixels along the longer side, all sheets in one file, and the drawing tool has to keep the original page as it is and draw the six things that the comment at the top of `lay_out_pages.py` lists. A tool that is missing isn't installed: without one for each job, neither PDF can be offered.

## Make them

The report needs the marked-up drawing, so make that first, also when only the report was picked. In a shell, with the folder of this skill, the drawing, and a temporary folder that holds `review.json`:

```sh
cksum '<drawing.pdf>'
sed -n '/^# draw_pages.py$/,/^# end$/p' '<skill folder>/PAGES.md' > '<temporary folder>/draw_pages.py'
pdftoppm -gray -scale-to 1600 '<drawing.pdf>' > '<temporary folder>/sheets.pgm'
pdftoppm -png -scale-to 4000 '<drawing.pdf>' '<temporary folder>/original'
python3 '<skill folder>/scripts/lay_out_pages.py' '<temporary folder>/review.json' --sheets '<temporary folder>/sheets.pgm' --font '<font.ttf>' --bold '<bold.ttf>' > '<temporary folder>/layout.json'
```

Act on each of its `problems` before going on: most of them are a place that is missing or wrong in `review.json`. Then:

```sh
python3 '<temporary folder>/draw_pages.py' marked '<temporary folder>' '<drawing.pdf>' '<font.ttf>' '<bold.ttf>'
pdftoppm -png -scale-to 4000 '<temporary folder>/marked.pdf' '<temporary folder>/marked'
pdftoppm -gray -scale-to 1600 '<temporary folder>/marked.pdf' > '<temporary folder>/marked.pgm'
python3 '<temporary folder>/draw_pages.py' report '<temporary folder>' '<drawing.pdf>' '<font.ttf>' '<bold.ttf>'
pdftoppm -gray -scale-to 1600 '<temporary folder>/report.pdf' > '<temporary folder>/report.pgm'
python3 '<skill folder>/scripts/check_pages.py' '<temporary folder>/layout.json' --sheets '<temporary folder>/sheets.pgm' --marked '<temporary folder>/marked.pgm' --report '<temporary folder>/report.pgm'
pdftoppm -png -scale-to 1600 '<temporary folder>/report.pdf' '<temporary folder>/look'
cksum '<drawing.pdf>'
```

`draw_pages.py` writes `marked.pdf` and `report.pdf` in the temporary folder. Run these commands in bash, also on Windows: PowerShell's `>` changes the bytes of a picture.

## Look at every page

The scripts can't tell whether a callout is the right one. Look at each page of `marked` and `look`, and zoom in where it is crowded:

- Each line ends at the callout that its comment is about, and each crop shows it.
- No comment hides anything or sits where it could be taken for a part of the drawing.
- Symbols print as symbols, and no text is cut off.

To move a comment, correct the `place` of its finding. Or add `"keep_clear": [[left, top, right, bottom]]` to `review.json`, in the same fractions as a place, for an area where no comment may go. Then lay out, draw and check again. Changing `layout.json` by hand would make the check worthless.

When a comment had no room, only its number is on the drawing, and its text is on a page after it: say so.

_Done when_: `problems` is empty for both scripts, or you have looked at what is left and can say why it is right, you have looked at every finished page, and the two `cksum` lines are the same.

## The drawing script

```python
# draw_pages.py
import glob
import io
import json
import sys

from pypdf import PdfReader, PdfWriter, Transformation
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

what, folder, drawing, font, bold = sys.argv[1:]  # what: "marked" or "report"
with open(f"{folder}/layout.json", encoding="utf-8") as file:
    pages = json.load(file)[what]
pdfmetrics.registerFont(TTFont("plain", font))
pdfmetrics.registerFont(TTFont("bold", bold))
pictures = {
    marked: [ImageReader(path) for path in sorted(glob.glob(f"{folder}/{name}-*.png"))]
    for marked, name in ((False, "original"), (True, "marked"))
}


def draw(pen, parts, height):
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
            picture = pictures[part["marked"]][part["picture"] - 1]
            pen.drawImage(picture, left - x1 * wide, height - top + y1 * high - high, wide, high)
        pen.restoreState()


made, drawn, sheets = PdfWriter(), io.BytesIO(), {}
if what == "marked":
    for number, sheet in enumerate(PdfReader(drawing).pages, 1):
        sheet = made.add_page(sheet)
        sheet.cropbox = sheet.mediabox
        sheet.pop("/AA", None)
        for note in sheet.get("/Annots") or []:  # keep what they show, and nothing that they start
            for action in ("/A", "/AA"):
                note.get_object().pop(action, None)
        sheets[number] = sheet
pen = canvas.Canvas(drawn)
for page in pages:
    wide, high = page["width"], page["height"]
    if sheet := sheets.get(page.get("sheet")):  # a turned sheet is as wide as its page is high
        wide, high = (sheet.mediabox.width, sheet.mediabox.height)[:: -1 if sheet.rotation % 180 else 1]
    pen.setPageSize((wide, high))
    pen.scale(float(wide) / page["width"], float(high) / page["height"])
    draw(pen, page["draw"], page["height"])
    pen.showPage()
pen.save()
for page, drawn_page in zip(pages, PdfReader(drawn).pages):
    if sheet := sheets.get(page.get("sheet")):
        box, turned = sheet.mediabox, sheet.rotation % 360
        x = box.right if turned in (90, 180) else box.left
        y = box.top if turned in (180, 270) else box.bottom
        sheet.merge_transformed_page(drawn_page, Transformation().rotate(turned).translate(x, y))
    else:
        made.add_page(drawn_page)
with open(f"{folder}/{what}.pdf", "wb") as file:
    made.write(file)
# end
```
