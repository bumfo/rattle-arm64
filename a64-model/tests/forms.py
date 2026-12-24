# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Reads the model's list of the forms of words."""

import terms

FORMS = """from A64.Encoding.Instruction use Form, instruction_part, is_allowed, layout
from A64.Encoding.Layout use Layout
from Prim.Native.Nat use ℕ
from std.Bool use Bool
from std.List use List, [], ◌∷◌

unfoldable all : List Form → List (Form × Bool × Layout)
all [] = []
all (f ∷ rest) = (f, is_allowed f, layout f) ∷ all rest

unfoldable forms : List (Form × Bool × Layout)
forms = all instruction_part.forms
"""

WIDTHS = {"flag": 1, "general": 5, "general_or_sp": 5, "vector": 5, "condition": 4, "any_shift": 2, "any_extend": 3,
          "sum_shift": 2, "index_extend": 3}


def name_of(term):
    if isinstance(term, int):
        return str(term)
    return " ".join(name_of(t) if isinstance(t, tuple) and len(t) == 1 else f"({name_of(t)})" if isinstance(t, tuple)
                    else str(t) for t in term)


def read(folder):
    """Yields each form's name, whether instructions may have it, the bits that it fixes, and what they are."""
    for _, form, (_, allowed, layout) in terms.normal_form(folder, "Forms", FORMS, "forms"):
        low, bits, value = 32, 0, 0
        for piece in layout:
            if piece[0] == "is":
                low -= piece[1]
                bits |= (1 << piece[1]) - 1 << low
                value |= piece[2] << low
            else:
                field = piece[1]
                low -= field[1] if len(field) > 1 else WIDTHS[field[0]]
        assert low == 0, form
        yield name_of(form), allowed[0] == "true", bits, value
