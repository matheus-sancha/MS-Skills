# Tests of dfx-review

`bash scripts/test.sh` runs them with Python's standard library.

## The invented parts

Eight machined parts, one spoiled page and one page with the text of a template, made for this skill. No real part, drawing or company data.

| Part | What it is | Planted faults |
|---|---|---|
| part-01 | Mounting plate | None |
| part-02 | Drive shaft | None |
| part-03 | Mounting plate | Undefined datum; hole locations not basic |
| part-04 | Mounting plate | Pocket corners too tight for the depth; extreme bore tolerance |
| part-05 | Mounting plate | Datum on a flatness tolerance; drawing and 3D model disagree on width |
| part-06 | Drive shaft | Lengths don't add up; thread too deep; no material; no general tolerance |
| part-07 | Mounting plate | No position for the holes from one edge; no thickness, pocket depth, units or drawing standard |
| part-08 | Drive shaft | No body diameter, thread depth, thread class, finish or datum B; every length has a tolerance |
| spoiled-page | Mounting plate, same as part-01 | None, but four callouts can't be read for sure |
| template-page | Plate with a cut corner and a blind hole | Title block with the sample text of a CAD template; no units, drawing standard or projection symbol; wrong scale; a repeated angle |

`parts/` holds a DXF, a PDF and a STEP model of each part, the spoiled page as a PDF, and the template page as a DXF and a PDF.
The scripts are tested on the DXF files. The PDFs and models are there for testing a whole review.

`answer-keys/` holds what a correct reading gives. Keep it and this file away from whoever, or whatever, takes the test.
A key gives a part's true units and drawing standard, also for part-07, whose sheet leaves them out.
In the spoiled page's key the values are the true ones, and `spoiled` lists the four callouts that a review must mark unsure.
In the template page's key, `template_text` lists the fields that give the template away: a review has to ask once whether the material, the general tolerance and the scale are real.

The script that made the parts needs other libraries, so it isn't here. Don't edit a part or a key by hand.
The drawings are clean and one script made them all, so results on them are a best case.

## The pages

`test_pages.py` draws each part's sheet from its DXF, asks for a finding about every callout on it, and checks the layout and the finished pages.
It also holds what `draw_pages.py` may keep of a page, and which libraries it may find. Three tests need `pdftoppm`, `pypdf`, `reportlab` and the DejaVu fonts, and are skipped without them, as in CI. One of them follows `PAGES.md` to the letter on part-06, upright and turned. Run them after a change to `PAGES.md` or `draw_pages.py`.

Before a release, make both PDFs from a real review of each part, run `check_pages.py` and look at every page.

## NIST's file

One test reads FTC 06, a free test model by NIST that stores its GD&T in the STEP file. It isn't copied here.
Get it from [NIST's download page](https://www.nist.gov/ctl/smart-connected-systems-division/smart-connected-manufacturing-systems-group/mbe-pmi-0) and run:

```bash
NIST_FTC_06=<path to nist_ftc_06_asme1_ap242-e2.stp> bash scripts/test.sh
```

Without it, that test is skipped with a message.
