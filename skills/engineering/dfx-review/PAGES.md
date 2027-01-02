# The report and the marked-up drawing

`lay_out_pages.py` decides where every comment, line, crop and text goes. `draw_pages.py` draws that, and `check_pages.py` compares the finished pages with it. Then you look.

## The tools

| Job | Known to work |
|---|---|
| Turn PDF pages into pictures | `pdftoppm`, from poppler |
| Draw on the drawing's own page, and make new pages | `draw_pages.py`, with `pypdf` and `reportlab` |
| A TrueType font, regular and bold | DejaVu Sans. Any other will do: a symbol it lacks is written in words |

```sh
command -v pdftoppm
python3 '<skill folder>/scripts/draw_pages.py' check
fc-list | grep -i -E 'dejavusans(-bold)?\.ttf'
```

On Windows the fonts are in `C:\Windows\Fonts`, such as `arial.ttf` and `arialbd.ttf`, and on a Mac in `/System/Library/Fonts/Supplemental`. Another tool can take a job when it is already here and does the whole of it: the picture files have to be grey PGM files, 1600 pixels along the longer side, all sheets in one file, and the drawing tool has to do what the comments in `lay_out_pages.py` and `draw_pages.py` say. A tool that is missing isn't installed: without one for each job, neither PDF can be offered.

## Make them

Run these in bash, also on Windows: PowerShell's `>` changes the bytes of a picture. They need the folder of this skill, the drawing, and a temporary folder that holds `review.json`. Each block needs the ones before it.

**1. Lay out**, always. When the command tool has a time limit, set it to at least three minutes. Act on each of the `problems` before going on: most of them are a place that is missing or wrong in `review.json`. "No room" names the comments that lost their fix, or all but their number: shorten their `fix` in `review.json` first, then move a `place` to another field or view where that is as true, and never drop one of several only to make room. What still has no room may stay so.

```sh
cksum '<drawing.pdf>'
pdftoppm -gray -scale-to 1600 -l 51 '<drawing.pdf>' > '<temporary folder>/sheets.pgm'
python3 '<skill folder>/scripts/lay_out_pages.py' '<temporary folder>/review.json' --sheets '<temporary folder>/sheets.pgm' --font '<font.ttf>' --bold '<bold.ttf>' > '<temporary folder>/layout.json'
```

**2. The marked-up drawing**, always: the report shows it.

```sh
python3 '<skill folder>/scripts/draw_pages.py' marked '<temporary folder>' '<drawing.pdf>' --font '<font.ttf>' --bold '<bold.ttf>'
pdftoppm -png -scale-to 4000 '<temporary folder>/marked.pdf' '<temporary folder>/marked'
pdftoppm -gray -scale-to 1600 '<temporary folder>/marked.pdf' > '<temporary folder>/marked.pgm'
```

**3. The report**, only when it was picked. Without it, leave `--report` and its file out of block 4.

```sh
pdftoppm -png -scale-to 4000 -l 51 '<drawing.pdf>' '<temporary folder>/original'
python3 '<skill folder>/scripts/draw_pages.py' report '<temporary folder>' --font '<font.ttf>' --bold '<bold.ttf>'
pdftoppm -gray -scale-to 1600 '<temporary folder>/report.pdf' > '<temporary folder>/report.pgm'
pdftoppm -png -scale-to 1600 '<temporary folder>/report.pdf' '<temporary folder>/look'
```

**4. Check**, always.

```sh
python3 '<skill folder>/scripts/check_pages.py' '<temporary folder>/layout.json' --sheets '<temporary folder>/sheets.pgm' --marked '<temporary folder>/marked.pgm' --report '<temporary folder>/report.pgm'
cksum '<drawing.pdf>'
```

`left_out` lists what the copy doesn't carry, such as a file attached to the drawing. Tell the engineer. When the check then says that a part of the drawing no longer shows at that place, it means its icon.

## Look at every page

The scripts can't tell whether a callout is the right one. Look at each page of `marked` and `look`, and zoom in where it is crowded:

- Each line ends at the callout that its comment is about, and each crop shows it.
- No line goes across a view that it could go around. `check_pages.py` names those that do.
- No comment hides anything or sits where it could be taken for a part of the drawing.
- Symbols print as symbols, and no text is cut off.

To move a comment, correct the `place` of its finding when it is wrong. Otherwise add `"keep_clear": [[left, top, right, bottom]]` to `review.json`, in the same fractions as a place, for an area where no comment may go. Then lay out, draw and check again. Changing `layout.json` by hand would make the check worthless.

A comment that had no room for its fix, or for more than its number, stands in full on a page after the drawing: tell the engineer which ones.

_Done when_: `problems` is empty for both scripts, or you have looked at what is left and can say why it is right, you have looked at every finished page, and the two `cksum` lines are the same.
