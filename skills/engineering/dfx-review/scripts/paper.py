"""A sheet of the drawing as a grid of cells: where there is ink, and which cells are the paper around the views."""

import math
import sys

sys.dont_write_bytecode = True  # leave no __pycache__ in the skill's folder

from common import grown, ink_of  # noqa: E402

CELLS = 400  # along the longer side of a sheet
GAP = 0.004  # of the sheet's longer side: what a comment leaves free around a callout
ROOM = (
    40  # cells: a smaller closed space is the inside of a letter or an arrow, a larger one is a view or a table's cell
)
ACROSS = 15  # so many cells inside a view, more than its callout asks for, and a line goes across it


class Paper:
    def __init__(self, picture):
        self.width, self.height, _ = picture
        self.long = max(self.width, self.height)
        self.cell = max(1, round(self.long / CELLS))
        self.columns, self.rows = -(-self.width // self.cell), -(-self.height // self.cell)
        self.cells = self.read_ink(picture)
        self.open, self.rooms = self.find_open_paper()
        self.gap = GAP * self.long
        self.depths = {}

    def read_ink(self, picture):
        """One byte for each cell: 1 when any pixel in it is ink."""
        width, height, _ = picture
        ink, wide, cells = ink_of(picture), self.columns * self.cell, bytearray()
        for top in range(0, height, self.cell):
            row = 0
            for y in range(top, min(top + self.cell, height)):
                row |= int.from_bytes(ink[y * width : (y + 1) * width].ljust(wide, b"\0"), "big")
            spread = row
            for step in range(1, self.cell):
                spread |= row >> 8 * step
            cells += spread.to_bytes(wide, "big")[self.cell - 1 :: self.cell]
        return cells

    def find_open_paper(self):
        """1 for each cell in the largest stretch of empty ones: the paper around the views, not inside an outline.

        And 1 for each cell in another stretch that isn't tiny: the inside of an outline.
        """
        seen, largest, rooms = bytearray(self.cells), [], bytearray(len(self.cells))
        for start in range(len(seen)):
            if seen[start]:
                continue
            seen[start], stretch = 1, [start]
            for cell in stretch:
                column = cell % self.columns
                around = (
                    cell - self.columns,
                    cell + self.columns,
                    cell - 1 if column else -1,
                    cell + 1 if column < self.columns - 1 else -1,
                )
                for next_cell in around:
                    if 0 <= next_cell < len(seen) and not seen[next_cell]:
                        seen[next_cell] = 1
                        stretch.append(next_cell)
            if len(stretch) >= ROOM:
                for cell in stretch:
                    rooms[cell] = 1
            if len(stretch) > len(largest):
                largest = stretch
        found = bytearray(len(seen))
        for cell in largest:
            found[cell], rooms[cell] = 1, 0
        return found, rooms

    def cells_in(self, box):
        left, top = max(0, int(box[0] // self.cell)), max(0, int(box[1] // self.cell))
        right, bottom = min(self.columns, math.ceil(box[2] / self.cell)), min(self.rows, math.ceil(box[3] / self.cell))
        return [y * self.columns + x for y in range(top, bottom) for x in range(left, right)]

    def along(self, line, outside=None):
        """The cells that a line passes through, outside one box."""
        (x, y, to_x, to_y), cell, last = line, self.cell, None
        steps = int(max(abs(to_x - x), abs(to_y - y)) / cell * 2) + 1
        step_x, step_y = (to_x - x) / steps, (to_y - y) / steps
        for step in range(steps + 1):
            at_x, at_y = x + step_x * step, y + step_y * step
            if outside and outside[0] <= at_x <= outside[2] and outside[1] <= at_y <= outside[3]:
                continue
            column, row = int(at_x // cell), int(at_y // cell)
            if 0 <= column < self.columns and 0 <= row < self.rows and (found := row * self.columns + column) != last:
                last = found
                yield found

    def beside(self, callout):
        """A callout with its own margin, which is no obstacle to its line."""
        return grown(callout, self.gap + self.cell)

    def depth(self, callout):
        """How many cells a line to this callout has to pass inside a view or table, by the shortest way."""
        if tuple(callout) not in self.depths:
            self.depths[tuple(callout)] = self.measure(callout)
        return self.depths[tuple(callout)]

    def measure(self, callout):
        left, top, right, bottom = (number / self.cell for number in self.beside(callout))
        nearest = math.inf
        for row in range(self.rows):
            down = max(top - row - 1, row - bottom, 0)
            if down < nearest:
                start = row * self.columns
                line = self.open[start : start + self.columns]
                here, after = line.rfind(1, 0, max(math.ceil(left), 0)), line.find(1, max(int(left), 0))
                for column in (here, after):
                    if column >= 0:
                        nearest = min(nearest, math.hypot(max(left - column - 1, column - right, 0), down))
        return nearest

    def crosses(self, line, callout):
        """Does a line from a comment to its callout go across a view or table?

        It does when it goes in and comes out again, or goes much further in than the shortest way to the callout.
        """
        inside, step = 0, 0  # steps: 1 on open paper, 2 then in an outline. Then open paper again: it came out
        for cell in self.along(line, self.beside(callout)):
            inside += not self.open[cell]
            if self.open[cell]:
                if step == 2:
                    return True
                step = 1
            elif self.rooms[cell] and step:
                step = 2
        return inside > ACROSS and inside > ACROSS + self.depth(callout)
