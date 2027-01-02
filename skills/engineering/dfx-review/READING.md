# Reading the drawing

Write down what the drawing says, not what it should say. Read every sheet as one part.

## A PDF

The picture decides, and the file's own text only helps. Use the PDF tools that the app already has. In a shell that has them, these work:

```sh
pdfinfo '<drawing.pdf>'
pdfimages -list -l 10 '<drawing.pdf>'
pdftoppm -l 10 -scale-to 2400 -png '<drawing.pdf>' '<temporary folder>/sheet'
pdftoppm -f 1 -l 1 -r 400 -x 0 -y 0 -W 1600 -H 1200 -png '<drawing.pdf>' '<temporary folder>/zoom'
pdftotext -layout -l 10 '<drawing.pdf>' '<temporary folder>/text.txt'
pdftotext -bbox -l 10 '<drawing.pdf>' '<temporary folder>/boxes.html'
```

With more than 10 pages, ask which ones show the part.

1. Look at each whole sheet, turned so that the title block reads normally.
2. Zoom in on every callout, until each character is clear. When this session can't zoom, say so, and mark what is too small to be certain.
3. Compare the picture with the text. Text that the picture doesn't show isn't on the drawing.
4. Take the place of each callout from `boxes.html`, which gives the box of every word and the size of its page: divide the one by the other. A slanted callout can come out as several words: take one box around them all. On a sheet that is turned in the file, the two numbers of its size are the wrong way round: swap them when the picture's shape says so. Without text in the file, measure it on the picture.

**A scan** is a sheet made of one picture, with or without recognised text behind it: `pdfimages -list` shows a single picture that fills the page, and lines turn into blocks when you zoom. A CAD export without text has its letters turned into lines, which stay sharp: read it from the picture alone.

## A DXF

```sh
python3 '<skill folder>/scripts/read_dxf.py' '<drawing.dxf>' > '<temporary folder>/drawing.json'
```

The comment at the top of the script describes the JSON. Go through all of it:

- **`frames`**: copy them as they are, and find what each one points to. A frame belongs to the note or size beside or above it, or to the feature at the end of its leader.
- **`dimensions` and `texts`**: every size, note and title block line. `from` and `to` say what a size measures. What has `layer_off` isn't on the drawing.
- **`shapes`**: the views. Group them by place into views, then name each feature: a circle in one view and dashed lines in another are one hole. A leader is often a plain line that starts at a note. This is how you see that a feature has no size or position. Never work out a missing size from `shapes`, or from the picture of a PDF: it stays missing. Measuring a view to compare it with a written size, as for the scale, is fine.
- **`warnings`**: act on each one. For GD&T that isn't in frame objects, ask for a PDF of the same drawing. Without one, read it from `texts`. Mark it unsure either way.

A program that turns the DXF into a picture can drop or move texts, so where they differ, the JSON is right.

## GD&T stored in a STEP file

When the user gives the model as well, add its frames to the summary as a list of their own:

```sh
python3 '<skill folder>/scripts/read_step.py' '<model.stp>'
```

## Unsure

Mark a value `"unsure": true` when any character of it is cut off, missing or a placeholder box, when something that covers or overprints it leaves doubt about a character, or when the picture and the text disagree. This goes for symbols too. Give your best reading. What the rest of the drawing makes likely doesn't make it certain. A value that reads clearly is never unsure, also when it looks wrong.

## review.json

```json
{"units": "mm", "general_tolerance": null, "general_ra": null, "general_ra_place": null,
 "notes": [{"text": "", "unsure": false, "place": [0, 0, 0, 0]}],
 "dimensions": [{"feature": "", "value": 0.0, "tolerance": "as drawn or null", "basic": false, "reference": false, "unsure": false, "place": [0, 0, 0, 0], "ra": null, "made_by": null}],
 "chains": [{"name": "", "parts": ["", ""], "overall": ""}],
 "frames": [{"feature": "", "characteristic": "", "tolerance": 0.0, "diameter_zone": false, "material_condition": "MMC | LMC | null", "datums": ["A"], "unsure": false, "place": [0, 0, 0, 0]}],
 "datums": [{"letter": "", "feature": "", "unsure": false, "place": [0, 0, 0, 0]}],
 "findings": [{"title": "", "severity": "serious | costly | minor | note", "rule": "", "where": "", "why": "", "fix": "", "sure": true, "place": [0, 0, 0, 0]}],
 "not_run": [{"check": "", "reason": ""}],
 "about": {"open": ["a question without an answer, as text"]}}
```

The comment at the top of `check_limits.py` describes the fields it reads, and how to write a tolerance. Beyond that:

- **`dimensions`**: one entry for each number, also for each one in a note: a pocket has a length, a width, a depth and a corner radius. Give each a `feature` name of its own. Write a size that the drawing gives twice as two entries with the same name.
- **`notes`**: the rest of what the drawing says, as written: material, standard, tolerance on angles, finish, title block.
- **A thread**: its diameter and its pitch are two entries with `"thread": true`, and the class as `tolerance`. Its depth is an ordinary size.
- **A common datum** is one entry in `datums`: `["A-B"]`.
- **A number with a character missing** is `null` and unsure. Put the callout in `notes` as far as it reads, with `?` for what is missing.
- **`units`**: when the drawing states none, use the likelier one here, and give what depends on it `"sure": false`, a finding on roughness too.
- **`made_by`**: the usual process, unless the drawing names one. Diameters and lengths of a turned part: `turned`. Faces, pockets, slots and outlines of other parts: `milled`. Holes: `bored` or `reamed` when any note on the drawing calls them that, otherwise `drilled`. A part that isn't machined, and the depth of a thread: `null`, and leave out what the script then asks for.
- **`chains`**: each row of sizes along one line whose parts together, end to end, cover the whole overall size. A row that stops short of an edge isn't one.
- **`place`**: the box around the callout, as left, top, right and bottom. In a PDF these are fractions of the sheet from 0 to 1, from its top left corner. In a DXF they are the drawing's own coordinates, and the script's point given twice will do: `[x, y, x, y]`. `null` when it has no place, as for something missing. A finding about several features takes a list of places. On any sheet but the first, the number of the sheet follows as a fifth number.
- On a drawing with several sheets, start `where` with the sheet.
