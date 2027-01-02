"""Reads the widths of a font's characters from its file, so that lay_out_pages.py can break lines."""

import sys

sys.dont_write_bytecode = True  # leave no __pycache__ in the skill's folder

from common import InputError, read_file  # noqa: E402


class Font:
    """The widths of a TrueType font's characters, from the tables that every such font has."""

    def __init__(self, path):
        self.data, self.path = read_file(path), path
        try:
            start = self.number(12, 4) if self.data[:4] == b"ttcf" else 0
            if self.data[start : start + 4] not in (b"\0\1\0\0", b"true", b"OTTO"):
                raise ValueError
            tables = {}
            for entry in range(start + 12, start + 12 + 16 * self.number(start + 4, 2), 16):
                tables[self.data[entry : entry + 4]] = self.number(entry + 8, 4)
            self.em = self.number(tables[b"head"] + 18, 2)
            many = self.number(tables[b"hhea"] + 34, 2)
            self.widths = [self.number(tables[b"hmtx"] + 4 * glyph, 2) for glyph in range(many)]
            self.glyphs = self.read_characters(tables[b"cmap"])
            if not (self.em and self.widths and self.glyphs.get(ord("?"))):
                raise ValueError
        except (KeyError, ValueError, IndexError):
            raise InputError(f"{path} isn't a TrueType font that can be read") from None

    def number(self, at, size):
        if at + size > len(self.data):
            raise ValueError
        return int.from_bytes(self.data[at : at + size], "big")

    def read_characters(self, at):
        """{character code: glyph}, from the widest Unicode table."""
        found = {}
        for entry in range(at + 4, at + 4 + 8 * min(self.number(at + 2, 2), 20), 8):
            table = at + self.number(entry + 4, 4)
            platform, encoding, form = self.number(entry, 2), self.number(entry + 2, 2), self.number(table, 2)
            if platform not in (0, 3) or (platform == 3 and encoding not in (1, 10)):
                continue
            if form == 4:
                glyphs = self.read_segments(table)
            elif form == 12:
                glyphs = {}
                for group in range(table + 16, table + 16 + 12 * min(self.number(table + 12, 4), 20_000), 12):
                    first, last, glyph = (self.number(group + 4 * part, 4) for part in range(3))
                    for code in range(first, min(last, 0x1FFFF) + 1):
                        glyphs[code] = glyph + code - first
            else:
                continue
            found = max(found, glyphs, key=len)
        return found

    def read_segments(self, table):
        many, found = self.number(table + 6, 2) // 2, {}
        ends, starts = table + 14, table + 16 + 2 * many
        for segment in range(many):
            last, first = self.number(ends + 2 * segment, 2), self.number(starts + 2 * segment, 2)
            shift = self.number(starts + 2 * (many + segment), 2)
            here = starts + 2 * (2 * many + segment)
            offset = self.number(here, 2)
            for code in range(first, min(last, 0xFFFE) + 1):
                glyph = code
                if offset:
                    glyph = self.number(here + offset + 2 * (code - first), 2)
                if glyph := (glyph + shift) % 65536 if glyph else 0:
                    found[code] = glyph
        return found

    def width(self, text, size):
        glyphs = (min(self.glyphs.get(ord(character), 0), len(self.widths) - 1) for character in text)
        return sum(self.widths[glyph] for glyph in glyphs) * size / self.em
