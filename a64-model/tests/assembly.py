# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Prints instructions of the model as assembly, in the form that `llvm-objdump -M no-aliases` prints."""

LANE = {"b8": 0, "h16": 1, "s32": 2, "d64": 3}
LETTER = "bhsdq"
ARRANGED = ["16b", "8h", "4s", "2d"]
HALF = ["8b", "4h", "2s", "1d"]
PRECISION = {"single": 2, "double": 3}


def signed(n, bits=64):
    return n - (1 << bits) if n >> (bits - 1) else n


def number(n):
    return f"#{n}"


def reg(r, size):
    letter = "w" if size == "w32" else "x"
    return {"reg": lambda: f"{letter}{r[1]}", "zr": lambda: letter + "zr",
            "reg_sp": lambda: f"{letter}{r[1]}", "sp": lambda: "wsp" if size == "w32" else "sp"}[r[0]]()


def vec(v, letter):
    return f"{letter}{v[1]}"


def arr(v, arrangement):
    return f"v{v[1]}.{arrangement}"


def lane_of(v, lane, index):
    return f"v{v[1]}.{LETTER[lane]}[{index}]"


def is_move(value, width):
    """Whether MOVZ or MOVN gives this value. For another one, objdump prints ORR with the zero register as MOV."""
    return any(x & ~(0xFFFF << s) == 0 for x in (value, 2**width - 1 - value) for s in range(0, width, 16))


def flag(b):
    return b[0] == "true"


def mask_value(field):
    """DecodeBitMasks of Arm's manual, for 64 bits."""
    n, r, s = field >> 12, field >> 6 & 63, field & 63
    length = (n << 6 | (~s & 63)).bit_length() - 1
    width = 1 << length
    ones, turn = s & (width - 1), r & (width - 1)
    element = (1 << (ones + 1)) - 1
    element = (element >> turn | element << (width - turn)) & ((1 << width) - 1)
    return sum(element << i for i in range(0, 64, width))


def integer(i, pc):
    name, a = i[0], i[1:]
    target = lambda n: number((pc + n) % 2**64)
    if name in ("add_number", "adds_number"):
        size, op, d, n, imm, shifted = a
        s = "s" if name == "adds_number" else ""
        return op[0] + s, reg(d, size[0]), reg(n, size[0]), number(imm), *(["lsl #12"] if flag(shifted) else [])
    if name == "add_shifted":
        size, op, sets, d, n, m, shift, count = a
        r = [reg(x, size[0]) for x in (d, n, m)]
        return op[0] + ("s" if flag(sets) else ""), *r, *([f"{shift[0]} #{count}"] if (count or shift[0] != "lsl") else [])
    if name in ("add_extended", "adds_extended"):
        size, op, d, n, m, extend, count = a
        wide = "x64" if size[0] == "x64" and extend[0] in ("uxtx", "sxtx") else "w32"
        plain = "uxtx" if size[0] == "x64" else "uxtw"
        word = extend[0]
        if word == plain and ("sp",) in (d, n):
            word = "lsl"
        end = [] if word == "lsl" and count == 0 else [word + (f" #{count}" if count else "")]
        return (op[0] + ("s" if name == "adds_extended" else ""), reg(d, size[0]), reg(n, size[0]), reg(m, wide), *end)
    if name == "add_carry":
        size, op, sets, d, n, m = a
        return ({"add": "adc", "sub": "sbc"}[op[0]] + ("s" if flag(sets) else ""),
                *[reg(x, size[0]) for x in (d, n, m)])
    if name == "multiply_add":
        size, op, *r = a
        return {"add": "madd", "sub": "msub"}[op[0]], *[reg(x, size[0]) for x in r]
    if name == "multiply_long":
        sign, d, n, m, x = a
        return sign[0][0] + "maddl", reg(d, "x64"), reg(n, "w32"), reg(m, "w32"), reg(x, "x64")
    if name == "multiply_high":
        return a[0][0][0] + "mulh", *[reg(x, "x64") for x in a[1:]]
    if name in ("logic_mask", "ands_mask"):
        size, op, d, n, bits = a if name == "logic_mask" else (a[0], ("and",), *a[1:])
        width = 32 if size[0] == "w32" else 64
        value = mask_value(bits) & ((1 << width) - 1)
        if (name, op[0], n) == ("logic_mask", "orr", ("zr",)) and not is_move(value, width):
            return "mov", reg(d, size[0]), number(signed(value, width))
        return op[0] + ("s" if name == "ands_mask" else ""), reg(d, size[0]), reg(n, size[0]), number(value)
    if name == "logic_shifted":
        size, op, d, n, m, shift, count = a
        return (op[0], *[reg(x, size[0]) for x in (d, n, m)],
                *([f"{shift[0]} #{count}"] if (count or shift[0] != "lsl") else []))
    if name == "move_piece":
        size, kind, d, bits, piece = a
        width = 32 if size[0] == "w32" else 64
        if kind[0] != "kept" and (bits or not piece) and not (kind[0] == "inverted" and width == 32 and bits == 65535):
            value = bits << 16 * piece
            return "mov", reg(d, size[0]), number(signed(value if kind[0] == "zeroed" else 2**width - 1 - value, width))
        return ({"inverted": "movn", "zeroed": "movz", "kept": "movk"}[kind[0]], reg(d, size[0]), number(bits),
                *([f"lsl #{16 * piece}"] if piece else []))
    if name == "address":
        page, d, offset = a
        if flag(page):
            return "adrp", reg(d, "x64"), number(((pc >> 12) + offset) * 4096 % 2**64)
        return "adr", reg(d, "x64"), number((pc + offset) % 2**64)
    if name == "bitfield":
        size, op, d, n, r, s = a
        return op[0], reg(d, size[0]), reg(n, size[0]), number(r), number(s)
    if name == "extract":
        size, d, n, m, low = a
        return "extr", *[reg(x, size[0]) for x in (d, n, m)], number(low)
    if name in ("two_sources", "one_source"):
        size, op, *r = a
        word = {"lslv": "lsl", "lsrv": "lsr", "asrv": "asr", "rorv": "ror"}.get(op[0], op[0])
        return word, *[reg(x, size[0]) for x in r]
    if name == "select":
        size, op, d, n, m, cond = a
        return op[0], *[reg(x, size[0]) for x in (d, n, m)], cond[0]
    if name in ("compare_if", "compare_number_if"):
        size, op, n, m, flags, cond = a
        second = reg(m, size[0]) if name == "compare_if" else number(m)
        return {"add": "ccmn", "sub": "ccmp"}[op[0]], reg(n, size[0]), second, number(flags), cond[0]
    if name == "rmif":
        return "rmif", reg(a[0], "x64"), number(a[1]), number(a[2])
    if name == "setf":
        return "setf16" if flag(a[0]) else "setf8", reg(a[1], "w32")
    if name == "read_flags":
        return "mrs", reg(a[0], "x64"), "NZCV"
    if name == "write_flags":
        return "msr", "NZCV", reg(a[0], "x64")
    if name == "branch":
        return "bl" if flag(a[0]) else "b", target(a[1])
    if name == "branch_if":
        return "b." + a[0][0], target(a[1])
    if name == "compare_branch":
        return "cbnz" if flag(a[1]) else "cbz", reg(a[2], a[0][0]), target(a[3])
    if name == "test_branch":
        return "tbnz" if flag(a[0]) else "tbz", reg(a[1], "x64" if a[2] > 31 else "w32"), number(a[2]), target(a[3])
    if name == "jump":
        return a[0][0], reg(a[1], "x64")
    if name == "nop":
        return "hint", "#0"
    if name == "barrier":
        return {"all": ("dmb", "ish"), "loads": ("dmb", "ishld"), "stores": ("dmb", "ishst"),
                "instructions": ("isb", "sy")}[a[0][0]]
    if name == "undefined":
        return "udf", number(a[0])
    if name == "breakpoint":
        return "brk", number(a[0])
    return (name,)


SCALED = {"strb": 0, "ldrb": 0, "ldrsb": 0, "strh": 1, "ldrh": 1, "ldrsh": 1, "ldrsw": 2}


def moved(move, t):
    """The mnemonic, the register's text and the log of the access's bytes."""
    name, _, letter = move[0].partition("_")
    if t[0] == "vec":
        return name, vec(t, letter), LETTER.index(letter)
    if name in ("str", "ldr", "stp", "ldp"):
        return name, reg(t, "w32" if letter == "w" else "x64"), 2 if letter == "w" else 3
    wide = letter == "x" or name in ("ldrsw", "ldpsw")
    return name, reg(t, "x64" if wide else "w32"), SCALED.get(name, 2)


def place(base, offset, mode="offset"):
    b = reg(base, "x64")
    if mode == "after":
        return [f"[{b}]", number(offset)]
    end = "!" if mode == "before" else ""
    return [f"[{b}, #{offset}]{end}" if offset or mode == "before" else f"[{b}]"]


def index_text(base, index, extend, scaled, log):
    wide = extend[0] in ("uxtx", "sxtx")
    word = "lsl" if extend[0] == "uxtx" else extend[0]
    end = "" if word == "lsl" and not flag(scaled) else f", {word}" + (f" #{log}" if flag(scaled) else "")
    return f"[{reg(base, 'x64')}, {reg(index, 'x64' if wide else 'w32')}{end}]"


HINTS = ["pld", "pli", "pst"]


def hint(n):
    level = n >> 1 & 3
    return f"{HINTS[n >> 3]}l{level + 1}{'strm' if n & 1 else 'keep'}" if level < 3 else f"#{n}"


def memory(i, pc):
    name, a = i[0], i[1:]
    base_name = name.replace("_vector", "")
    if base_name == "scaled":
        move, t, base, units = a
        word, text, log = moved(move, t)
        return word, text, *place(base, units << log)
    if base_name == "near":
        move, mode, t, base, offset = a
        word, text, _ = moved(move, t)
        if mode[0] == "offset":
            word = word.replace("ldr", "ldur").replace("str", "stur")
        return word, text, *place(base, signed(offset), mode[0])
    if base_name == "indexed":
        move, t, base, index, extend, scaled = a
        word, text, log = moved(move, t)
        return word, text, index_text(base, index, extend, scaled, log)
    if base_name == "literal":
        word, text, _ = moved(a[0], a[1])
        return word, text, number((pc + a[2]) % 2**64)
    if base_name == "pair":
        move, mode, t, u, base, units = a
        word, text, log = moved(move, t)
        return word, text, moved(move, u)[1], *place(base, signed(units) << log, mode[0])
    if name == "prefetch":
        return "prfm", hint(a[0]), *place(a[1], a[2] * 8)
    if name == "prefetch_near":
        return "prfum", hint(a[0]), *place(a[1], signed(a[2]))
    if name == "prefetch_indexed":
        return "prfm", hint(a[0]), index_text(*a[1:], 3)
    lane = LANE[(a[0] if name not in ("load_ordered", "fetch") else a[1])[0]]
    if name in ("load_all_lanes", "load_lane", "store_lane"):
        *_, t, base = a
        where = [f"[{reg(base, 'x64')}]"]
        if name == "load_all_lanes":
            return "ld1r", f"{{ v{t[1]}.{ARRANGED[lane]} }}", *where
        return "ld1" if name == "load_lane" else "st1", f"{{ v{t[1]}.{LETTER[lane]} }}[{a[1]}]", *where
    size = "x64" if lane == 3 else "w32"
    end = ["b", "h", "", ""][lane]
    *_, t, base = a
    registers = [reg(t, size), f"[{reg(base, 'x64')}]"]
    if name == "load_ordered":
        return a[0][0] + end, *registers
    if name == "store_release":
        return "stlr" + end, *registers
    word = {"compare_swap": "casal", "swap": "swpal"}.get(name)
    if name == "fetch":
        word = {"add": "ldaddal", "clear": "ldclral", "xor": "ldeoral", "or": "ldsetal", "signed_max": "ldsmaxal",
                "signed_min": "ldsminal", "unsigned_max": "ldumaxal", "unsigned_min": "lduminal"}[a[0][0]]
    return word + end, reg(a[-3], size), *registers


def small_float(byte):
    """The float that eight bits stand for."""
    exponent = (byte >> 4 & 7 ^ 4) - 3
    value = (16 + (byte & 15)) / 16 * 2.0**exponent
    return "#%.8f" % (-value if byte >> 7 else value)


def spread(byte):
    return sum(0xFF << 8 * i for i in range(8) if byte >> i & 1)


def vector(i, pc):
    name, a = i[0], i[1:]
    if name in ("three_same", "permute"):
        op, lane, d, n, m = a
        return op[0], *[arr(x, ARRANGED[LANE[lane[0]]]) for x in (d, n, m)]
    if name == "bitwise":
        return a[0][0], *[arr(x, "16b") for x in a[1:]]
    if name == "bitwise_four":
        return a[0][0], *[arr(x, "16b") for x in a[1:]]
    if name == "one_same":
        op, lane, d, n = a
        l = LANE[lane[0]]
        word, _, zero = op[0].partition("_")
        wide = l + 1 if word in ("saddlp", "uaddlp", "sadalp", "uadalp") else l
        return {"mvn": "not"}.get(word, word), arr(d, ARRANGED[wide]), arr(n, ARRANGED[l]), *(["#0"] if zero else [])
    if name == "count_low":
        return "cnt", arr(a[0], "8b"), arr(a[1], "8b")
    if name == "narrow":
        op, high, lane, d, n = a
        l = LANE[lane[0]]
        return op[0] + "2" * flag(high), arr(d, (ARRANGED if flag(high) else HALF)[l]), arr(n, ARRANGED[l + 1])
    if name == "across":
        op, lane, d, n = a
        l = LANE[lane[0]]
        return op[0], vec(d, LETTER[l + (op[0][1:] == "addlv")]), arr(n, ARRANGED[l])
    if name == "add_across_low":
        return "addv", vec(a[0], "b"), arr(a[1], "8b")
    if name == "add_two":
        return "addp", vec(a[0], "d"), arr(a[1], "2d")
    if name == "long":
        op, high, lane, d, n, m = a
        l = LANE[lane[0]]
        narrow = (ARRANGED if flag(high) else HALF)[l]
        return (op[0] + "2" * flag(high), arr(d, ARRANGED[l + 1]),
                arr(n, ARRANGED[l + 1] if op[0][1:] == "addw" else narrow), arr(m, narrow))
    if name == "dot":
        return a[0][0][0] + "dot", arr(a[1], "4s"), arr(a[2], "16b"), arr(a[3], "16b")
    if name in ("shift_left", "shift_right"):
        op, lane, d, n, count = a
        return op[0], arr(d, ARRANGED[LANE[lane[0]]]), arr(n, ARRANGED[LANE[lane[0]]]), number(count)
    if name in ("shl_low", "uqshl_low", "ushr_low"):
        return name[:-4], vec(a[0], "d"), vec(a[1], "d"), number(a[2])
    if name == "shift_narrow":
        l = LANE[a[0][0]]
        return "shrn", arr(a[1], HALF[l]), arr(a[2], ARRANGED[l + 1]), number(a[3])
    if name == "shift_long":
        sign, high, lane, d, n, count = a
        l = LANE[lane[0]]
        return (sign[0][0] + "shll" + "2" * flag(high), arr(d, ARRANGED[l + 1]),
                arr(n, (ARRANGED if flag(high) else HALF)[l]), number(count))
    if name == "extract":
        return "ext", *[arr(x, "16b") for x in a[:3]], number(a[3])
    if name == "table":
        op, d, n, m = a
        table = f"{{ v{n[1]}.16b" + (f", v{(n[1] + 1) % 32}.16b }}" if op[0] == "tbl2" else " }")
        return op[0][:3], arr(d, "16b"), table, arr(m, "16b")
    if name in ("fill_bytes", "fill_halves", "fill_words", "fill_words_ones", "fill_mask", "fill_float"):
        if name == "fill_bytes":
            return "movi", arr(a[0], "16b"), number(a[1])
        if name == "fill_mask":
            d = arr(a[1], "2d") if flag(a[0]) else vec(a[1], "d")
            return "movi", d, number(spread(a[2]))
        if name == "fill_float":
            return "fmov", arr(a[1], ARRANGED[PRECISION[a[0][0]]]), small_float(a[2])
        inverts, d, byte, step = a
        word = "mvni" if flag(inverts) else "movi"
        shift = f"msl #{8 * step + 8}" if name == "fill_words_ones" else f"lsl #{8 * step}"
        return (word, arr(d, "8h" if name == "fill_halves" else "4s"), number(byte),
                *([shift] if step or name == "fill_words_ones" else []))
    if name in ("float_long", "float_narrow"):
        high, d, n = a
        narrow, word = arr(d if name == "float_narrow" else n, "4s" if flag(high) else "2s"), "2" * flag(high)
        return ("fcvtl" + word, arr(d, "2d"), narrow) if name == "float_long" else ("fcvtn" + word, narrow, arr(n, "2d"))
    if name in ("float_three", "float_one", "float_by_lane"):
        op, precision, *r = a
        p = PRECISION[precision[0]]
        if name == "float_by_lane":
            d, n, m, index = r
            return op[0], arr(d, ARRANGED[p]), arr(n, ARRANGED[p]), lane_of(m, p, index)
        return op[0], *[arr(x, ARRANGED[p]) for x in r]
    lane = LANE[(a[0] if name != "signed_word" else a[1])[0]]
    size = "x64" if lane == 3 else "w32"
    if name == "repeat_lane":
        return "dup", arr(a[1], ARRANGED[lane]), lane_of(a[2], lane, a[3])
    if name == "one_lane":
        return "mov", vec(a[1], LETTER[lane]), lane_of(a[2], lane, a[3])
    if name == "repeat_word":
        return "dup", arr(a[1], ARRANGED[lane]), reg(a[2], size)
    if name == "insert_lane":
        return "ins", lane_of(a[1], lane, a[2]), lane_of(a[3], lane, a[4])
    if name == "insert_word":
        return "ins", lane_of(a[1], lane, a[2]), reg(a[3], size)
    if name == "unsigned_word":
        return "umov", reg(a[1], size), lane_of(a[2], lane, a[3])
    if name == "signed_word":
        return "smov", reg(a[2], a[0][0]), lane_of(a[3], lane, a[4])
    raise KeyError(name)


def float(i, pc):
    name, a = i[0], i[1:]
    letter = lambda p: "s" if p[0] == "single" else "d"
    if name in ("one", "two", "three"):
        return a[0][0], *[vec(x, letter(a[1])) for x in a[2:]]
    if name == "convert":
        to = letter(a[0])
        return "fcvt", vec(a[1], to), vec(a[2], "d" if to == "s" else "s")
    if name == "compare":
        return "fcmp", vec(a[1], letter(a[0])), vec(a[2], letter(a[0]))
    if name == "compare_zero":
        return "fcmp", vec(a[1], letter(a[0])), "#0.0"
    if name == "compare_if":
        return "fccmp", vec(a[1], letter(a[0])), vec(a[2], letter(a[0])), number(a[3]), a[4][0]
    if name == "select":
        return "fcsel", *[vec(x, letter(a[0])) for x in a[1:4]], a[4][0]
    if name == "from_byte":
        return "fmov", vec(a[1], letter(a[0])), small_float(a[2])
    if name in ("from_word", "to_word"):
        size, d, n = a
        v = "s" if size[0] == "w32" else "d"
        return ("fmov", vec(d, v), reg(n, size[0])) if name == "from_word" else ("fmov", reg(d, size[0]), vec(n, v))
    if name == "high_from_word":
        return "fmov", lane_of(a[0], 3, 1), reg(a[1], "x64")
    if name == "high_to_word":
        return "fmov", reg(a[0], "x64"), lane_of(a[1], 3, 1)
    if name == "from_integer_in_place":
        return "scvtf", vec(a[1], letter(a[0])), vec(a[2], letter(a[0]))
    sign, precision, size, d, n, *power = a
    if name == "to_integer":
        return "fcvtz" + sign[0][0], reg(d, size[0]), vec(n, letter(precision))
    return sign[0][0] + "cvtf", vec(d, letter(precision)), reg(n, size[0]), *map(number, power)


KINDS = {"integer": integer, "memory": memory, "vector": vector, "float": float}


def text(instruction, pc):
    kind, inner = instruction
    mnemonic, *operands = KINDS[kind](inner, pc)
    return (mnemonic + " " + ", ".join(operands)).strip()
