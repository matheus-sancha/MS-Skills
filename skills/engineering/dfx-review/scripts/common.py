"""What the three scripts share: reading the one file they are given, and printing JSON.

Nothing here or in the scripts uses the network or writes a file.
"""

import argparse
import json
import os
import re
import stat
import sys
from decimal import Decimal

LARGEST_FILE = 200 * 1024 * 1024  # bytes

# A number as drawings write it: 0.05, .05 or 0,05. The limits keep a long run of digits from slowing the search.
NUMBER = r"(?:[0-9]{1,9}(?:[.,][0-9]{1,9})?|[.,][0-9]{1,9})"


class InputError(Exception):
    """The input can't be used. The message is shown to the user."""


class Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise InputError(f"wrong command: {message}")


def run(work, description, options=()):
    """Runs work(path, options...) and prints what it returns, or {"error": reason} with exit status 1."""
    parser = Arguments(description=description)
    parser.add_argument("file")
    for option in options:
        parser.add_argument(f"--{option}", metavar="FILE")
    try:
        arguments = parser.parse_args()
        result = work(arguments.file, *(getattr(arguments, option) for option in options))
        output, status = json.dumps(result, default=float, allow_nan=False), 0
    except InputError as error:
        output, status = json.dumps({"error": str(error)}), 1
    except (MemoryError, RecursionError):
        output, status = json.dumps({"error": "the file is too large or too deeply nested to read"}), 1
    except Exception as error:  # a fault in the script still has to reach the caller as JSON
        output, status = json.dumps({"error": f"the script failed on this file: {type(error).__name__}: {error}"}), 1
    print(output)
    sys.exit(status)


def read_file(path):
    """The bytes of an ordinary file, up to LARGEST_FILE."""
    try:
        found = os.stat(path)
        if not stat.S_ISREG(found.st_mode):
            raise InputError(f"cannot read {path}: it is not a file")
        if found.st_size > LARGEST_FILE:
            raise InputError(f"cannot read {path}: it is larger than {LARGEST_FILE // 1024**2} MB")
        with open(path, "rb") as file:
            return file.read()
    except (OSError, ValueError) as error:
        raise InputError(f"cannot read {path}: {getattr(error, 'strerror', None) or error}") from None


def decimal(text):
    """The value of a NUMBER, or None when its comma could mean thousands: 1,500."""
    if re.fullmatch(r"[1-9][0-9]{0,2},[0-9]{3}", text):
        return None
    return Decimal(text.replace(",", "."))


def frame(callout, row):
    """An empty tolerance frame in the review's schema. `feature` and `place` are for the reviewer to fill in."""
    return {
        "feature": "",
        "characteristic": None,
        "tolerance": None,
        "diameter_zone": None,
        "material_condition": None,
        "datums": [],
        "unsure": False,
        "place": None,
        "datum_modifiers": {},
        "modifiers": [],
        "callout": callout,
        "row": row,
        "why": [],
    }


def doubt(frame, reason):
    """Marks a frame unsure, and says why."""
    frame["unsure"] = True
    frame["why"].append(reason)


def quote(text):
    return repr(text if len(text) <= 40 else text[:40] + "...")
