# The checks

**Severity.** Serious: the part can't be made, checked or fitted as drawn. Costly: it can be made, but at needless cost. Minor: worth fixing. Note: for information.

The engineer never sees the numbers in these tables. In `rule` and `not_run`, name the check in words and give its source: "Thread depth against its diameter (Machinery's Handbook, 29th edition, p. 2021)", "Positions are located by basic dimensions (ASME Y14.5-2018, 10.2)", "Material is stated (general guidance)". Without a source in the table, it is general guidance. State every rule in your own words.

## What the drawing must state

| Line | The drawing states | When missing |
|---|---|---|
| 1 | Material, with grade and condition | Serious without a grade. Minor when only the condition is missing |
| 2 | A size for every hole, shaft, slot, pocket and thread, and for the outside of the part | Serious |
| 3 | A position for every feature, in every direction | Serious |
| 4 | A tolerance for every dimension, its own or a general one. Machinery's Handbook, 29th edition, p. 627 | Serious |
| 5 | The depth of every blind hole, pocket and thread | Serious |
| 6 | Units | Serious |
| 7 | How many times a repeated feature occurs | Minor. Serious when the views don't show it |
| 8 | Enough views, sections and hidden lines to show every feature | Serious when a feature can't be understood |
| 9 | Every datum that a frame uses, marked on the part | Serious |
| 10 | Thread standard, pitch and class | Minor |
| 11 | Surface finish: a general one, and one of its own on fits and seals | Minor |
| 12 | Edge condition: break or deburr, with a limit | Minor |
| 13 | Inside corner radii, also at the shoulders of a shaft and where two straight edges of the outline meet inwards. Between the floor and the walls of a pocket or slot, only when rule 5 finds it deep, and then minor | Minor. Serious in a deep pocket |
| 14 | Whether sizes apply before or after a heat treatment or coating. Only when the drawing calls for one | Minor. Serious when a fit depends on it |
| 15 | The drawing standard, with its year. Tornincasa, *Technical Drawing for Product Design* (Springer, 2021), section 4.6 | Minor. Serious when the drawing has tolerance frames and names no standard: a missing year alone is minor |
| 16 | First- or third-angle symbol | Minor. Serious when no plane cuts the part into two mirror halves and nothing in the views, such as a hidden line, settles the projection: its mirror image could be made. With one view it isn't needed |
| 17 | Part number, revision and scale | Minor. Also minor: a scale that contradicts the views, when every size is written out |

- Go feature by feature through the views for lines 2, 3 and 5. For each one, name the size, the position along each axis, and the depth. A missing one shows only when you look for it.
- Put minor gaps on lines 12, 16 and 17 in **one** finding.
- One gap is one finding, also when many sizes share it, such as a missing general tolerance.
- When a fit has no finish of its own and the general one is too rough for it, line 11 and the script's finding on its roughness are one finding.

These two are minor, whatever lines 3 and 4 say:

- A feature centered on another, in words or only drawn on its axis, with no tolerance for how far off centre it may be.
- Two or more journals on one shaft, with no tolerance that aligns them with each other.

## Text of the template

A filled-in title block is no proof: CAD programs start a sheet with sample text. Signs are a field that repeats its own label ("Title", "Name", "DN"), a number such as "ST1", a pattern such as "YYYY-MM-DD", or a sample person. FreeCAD's sample sheet also fills in a stainless steel number, ISO 2768-m and 1:1, which look real.

When **one** field is clearly sample text, every field may be. Step 4 then asks once whether the material, the general tolerance and the scale are real. Until the engineer confirms the material, it counts as not stated: serious, with `"sure": false`. When the engineer says that they are the template's, the material and the general tolerance are missing for certain (lines 1 and 4). The sample fields themselves are one minor gap, on line 17.

## Sizes that repeat or contradict

`check_limits.py` finds sizes that don't add up (serious), a chain in which every size has a tolerance (minor), a size given twice (minor), and one given with two tolerances (serious). Machinery's Handbook, 29th edition, pp. 626-629.

It can't see a point that is fixed twice, once by lengths and once by an angle. Go around the outline corner by corner, and through each pattern of holes, and tick the sizes that fix each point. A size left over when every point is fixed repeats the others: minor, and the fix makes it a reference size or removes it. Example: both lengths of a cut corner, and its angle. Don't work out whether the values agree.

These are clear faults, and serious: one size with two different values, a callout that contradicts a view (a wrong scale is line 17), and a title or material that doesn't fit the part in the views. When the views show a machined part all the same, run the machining rules and say so.

## GD&T: ASME Y14.5-2018

Skip these on an ISO drawing, and list them in `not_run`; line 9 still applies. When no standard is named and nothing points to ISO, check them and say that you assumed ASME. The first four hold in the 2009 edition too, under other clause numbers.

| Check | When it fails | Clause |
|---|---|---|
| Basic dimensions locate every feature that has a position tolerance, from its datums and within its pattern | Serious | 10.2 |
| Position applies to a feature of size, such as a hole, slot, tab or shaft. A plain surface takes profile instead | Serious | 10.2 |
| Flatness, straightness, circularity and cylindricity name no datum | Serious | 8.4 |
| Every datum in a frame is marked on the part. Same finding as line 9 | Serious | 7.8 |
| Concentricity and symmetry aren't used: the 2018 edition removed them. Suggest position or runout. Not a fault on a drawing that names an older edition | Minor | Appendix A, A-8.4 |

## Machining

These are generic limits, from shop and tool-maker guides unless a source is given, and the guides disagree. A limit of the user's shop wins: then say that other shops may charge more. Rules in millimetres hold for inch drawings after converting. Report in the drawing's own unit.

| Rule | Check | Finding |
|---|---|---|
| 1 | Tolerance grade against process | From `check_limits.py` |
| 2 | General tolerance | Line 4 |
| 3 | Roughness against process, and against the tolerance | From `check_limits.py` |
| 5 | Pocket or slot deeper than 4 times its width | Costly |
| 6 | Inside corner radius under 1/3 of the pocket's depth | Costly. Serious when sharp, or under 1/10 of the depth: the cutter that fits then reaches over 5 times its own diameter |
| 7 | Drilled hole deeper than 6 times its diameter | Costly |
| 8 | Hole under 2.5 mm, or a size no standard drill has | Note |
| 9 | Flat bottom asked of a drilled hole in a note or a size. One that is only drawn flat doesn't count (Machinery's Handbook, 29th edition, p. 867) | Costly. Serious when the drill's cone has no room before the next face |
| 11 | Thread deeper than 3 times its diameter (same book, p. 2021) | Costly |
| 12 | Room between the end of a blind thread and the bottom of its hole under 5 times the pitch (same book, p. 2015, gives the length of a tap's tip; the limits are this skill's own) | Minor. Serious under 1.5 times the pitch |
| 13 | Thread under M6 or 1/4 inch, or a size that isn't standard | Note |
| 16 | Turned part longer than 3 times its diameter. On a stepped shaft, take the whole length and the diameter of the longest section | Note: needs a tailstock. Over 10 times, costly: needs a steady rest |
| 17 | Bored hole deeper than 3 times its diameter | Note |
| 18 | Turned wall under 0.5 mm, or outside groove under 1.2 mm wide or over 24 mm deep | Costly. An inside groove: note |
| – | Thread cut up to a shoulder without a relief groove (same book, p. 1174) | Minor |

- A depth read in a side view is the largest that the slot or pocket can have. When another view shows that its top edge slopes or steps, write "up to", set `"sure": false`, and say that the drawing doesn't show the shape of the floor.
- A blind thread needs its own depth (line 5). When only the depth of its tapping hole is missing, rules 7 and 12 both go in `not_run`.
- When a size that a rule needs is missing, the missing size is the finding, and the rule goes in `not_run`.

## Checks that need a 3D model

List each one in `not_run`, by name. The reason is that there is no 3D model or, when the user gave one, that this version doesn't measure it yet.

- Sizes of the drawing against the model
- Wall thickness
- Drill entry and exit, and holes that cross
- Tool access and undercuts
- Number of setups
