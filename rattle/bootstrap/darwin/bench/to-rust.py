#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# to-rust.py [OPTION..] LABEL FOLDER: makes real Rust of a `rattle_binary` of this repository and of the crates below
# it, such as //examples/zlib/benchmark/drivers/rattle:driver, so that rustc can compile the source that Rattle does.
# FOLDER gets `src` with a folder for each crate, `build.sh`, which builds the program with rustc, and `changes.txt`, which lists
# all that was replaced by hand (HAND, below) and counts what was dropped or renamed by rule. `sources.txt` lists the files read.
#
#   --checks rattle   Indices, `split_at` and `split_at_mut` are checked only in modules of the Rust dialect, as Rattle
#                     has them at its dev and O3 levels (the default)
#   --checks rust     They are checked everywhere, as Rust has them
#   --define N=V      chooses in the `select`s of the build files, as build-target.py does: variant=lean-zip
#   --math system     `x.sin()` and the like are those of macOS, and not those of Rattle's library, which is the default
#                     (`rattle`). They are other algorithms, whose results differ in some last bits
#   --heap system     The program allocates with macOS's malloc, and not with Rattle's heap, which is the default
#                     (`rattle`): a program of many small blocks can spend a third of its time in malloc
#   --tree DIR        the folder `rattle` of a repository, by default the one that this script is in
#
# How it works. A file is read as tokens, and the text of contracts is found by the rule that Rattle's own macro
# expander has (Finder in compiler/syntax/expand/src/antt_text.rt), and in closures' headers. What rustc lacks is then cut out or replaced in the
# text, and everything else, with its line numbers, stays as it was:
#   - contracts, ghost blocks, fields and members, `prove!`, `level` parameters, `logic` and their bounds
#   - impls and imports of traits that only proofs use (GHOST_TRAITS), and `Drop` as a bound or in a `derive`
#   - marks such as `#[total]`, and the choice of a dialect or a target
#   - the machine code of an `asm fn`, which leaves its body in plain Rattle, as in every unproved build of Rattle
#   - names of Rattle's library that Rust's lacks, which become those of the crate in `shim/` (LIBRARY)
#   - `x.sin()` and other elementary functions, which become Rattle's own, converted like the rest (MATH)
# The program's allocator is library/heap, converted like the rest, with shim/host.rs in place of `core` (HEAP_PATHS).
# With --checks rattle, `a[i]` becomes `a[Ix(i)]`, whose impls in the shim don't check, and `split_at` is `cut_at`.

import builtins, os, pathlib, re, sys

here = os.path.dirname(os.path.realpath(__file__))
tree = os.path.realpath(os.path.join(here, '..', '..', '..'))

# ---- What differs between the two languages' libraries

# Paths in `core`, `alloc` or `std`, without that first name. None is dropped, wherever it is imported.
LIBRARY = {
    'slice::chunk_at_mut': 'shim::chunk_at_mut',
    'vec::Zeroable': 'shim::Zeroable',
    'thread::join': 'shim::join',
    'alloc::out_of_memory': 'shim::out_of_memory',
    'io::read': 'shim::read',
    'io::write': 'shim::write',
    'io::Errno': 'shim::Errno',
    'simd::StdFloat': 'std::simd::StdFloat',
    'sync::SetOnce': 'shim::SetOnce',
    'env::try_args': 'shim::try_args',
    'marker::Model': None,
    'marker::Owns': None,
    'ops::Unconditional': None,
}
GHOST_TRAITS = {'Model', 'Owns', 'Unconditional'}
# Bounds that rustc has no use for. `T: Drop` means there that `T` has a destructor.
GHOST_BOUNDS = {'Drop', 'Unconditional'}
GHOST_ATTRIBUTES = {
    'total', 'partial', 'never_panics', 'unconfined', 'may_dangle', 'dialect', 'targets', 'spec', 'derive_where',
    'keyed_by', 'uses',
}

# The elementary functions. These files of library/core/src/num/elementary become modules of shim/elementary.rs, which
# has a trait for each file that adds methods to the floats.
MATH = {'arc': 'Arc', 'common': None, 'double': None, 'exact': None, 'log': 'Log', 'powi': 'Powi', 'quarter_turns': None,
        'tables/arc': None, 'tables/log': None, 'tables/sine': None, 'trig': 'Trig'}
MATH_METHODS = {'sin', 'cos', 'sin_cos', 'tan', 'asin', 'acos', 'atan', 'atan2', 'ln', 'log', 'log2', 'log10', 'ln_1p',
                'asinh', 'acosh', 'atanh', 'powi'}
MATH_PATHS = [('crate::num::elementary::', 'crate::elementary::'), ('crate::num::MaybeNan', 'crate::elementary::MaybeNan'),
              ('crate::intrinsics::', 'crate::elementary::intrinsics::'), ('crate::hint::', 'std::hint::'),
              ('MaybeNan::new(', 'crate::elementary::number(')]

# library/heap becomes the crate `rattle_heap`, and shim/host.rs its module `host`.
HEAP_PATHS = [('core::operations', 'crate::host::operations'), ('core::alloc::', 'crate::host::'),
              ('use os::thread_local;', '')]

# By file: text that rustc refuses, what replaces it, and why. The text has to occur once.
HAND = {
    'examples/zlib/blocks/src/tokens.rt': [
        ('(both >> 8 << 23)', '(both >> u32x8::splat(8) << u32x8::splat(23))',
         "std::simd has no shift of a vector by a scalar"),
    ],
    'third_party/lean-zip/lean_deflate/src/samples.rt': [
        ('fn log(n: u16) -> u64 {', '#[inline(never)] fn log(n: u16) -> u64 {',
         "LLVM 23.1's loop vectorizer takes exponential time (vputils::onlyFirstLaneUsed) once this is inlined in the "
         "loop of has_high_entropy"),
    ],
    'library/core/src/num/elementary/log.rt': [
        ('rounding_cast(base.ln())', 'rounding_cast::<f64, Real>(base.ln())', "rustc doesn't find this type itself"),
    ],
    'library/heap/src/lib.rt': [
        ('static HEAP: Current;', 'static HEAP: Current = Current(UnsafeCell::new(0 as *mut Local));',
         "a static needs a value"),
        ('#[thread_local]\npub static ENDING: thread_local::ThreadLocal<Ending>;',
         'std::thread_local! {\nstatic ENDING: UnsafeCell<Option<Ending>> = const { UnsafeCell::new(None) }; }',
         "Rust's library has its own way to end a thread"),
        ('thread_local::replace(&raw const ENDING, ending, thread_local::destroy::<Ending>, thread_local::stage(&raw const ENDING))',
         'ENDING.try_with(|it| std::mem::replace(&mut *it.get(), ending)).unwrap_or(None)', "of the same"),
    ],
    'library/heap/src/shared.rt': [
        ('static SHARED: Shared = Shared {', 'static mut SHARED: Shared = Shared {', "it changes"),
    ] + [
        ('&raw const SHARED.%s as *mut %s' % it, 'unsafe { &raw mut SHARED.%s as *mut %s }' % it, "of the same")
        for it in [('next_id', 'usize'), ('spare_segment', '*mut Segment'), ('spares', 'Spares'), ('spare_heap', '*mut u8')]
    ],
    'library/heap/src/slots.rt': [
        ('static WAITING: Slots', 'static mut WAITING: Slots', "it changes"),
        ('&raw const WAITING.0[at] as *mut *mut Block\n', 'unsafe { (&raw mut WAITING.0).cast::<*mut Block>().add(at) }\n',
         "an index of a `static mut` makes a reference"),
    ],
    'library/heap/src/alloc/kept.rt': [
        ('static KEPT: Kept', 'static mut KEPT: Kept', "it changes"),
        ('&raw const KEPT.0[slot] as *mut *mut u8', '(&raw mut KEPT.0).cast::<*mut u8>().add(slot)',
         "an index of a `static mut` makes a reference"),
    ],
}

# ---- Tokens

OPENING, CLOSING = {'(': ')', '[': ']', '{': '}'}, {')', ']', '}'}
PUNCTUATION = sorted(['<<=', '>>=', '...', '..=', '::', '->', '=>', '==', '!=', '<=', '>=', '&&', '||', '+=', '-=', '*=',
                      '/=', '%=', '^=', '&=', '|=', '..', '<<', '>>'], key=len, reverse=True)
KEYWORDS = set('''as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod
    move mut pub ref return static struct super trait true type unsafe use where while'''.split())
NUMBER = re.compile(r'0[xob][0-9a-fA-F_]+\w*|[0-9][0-9_]*(?:\.(?![.\w])|\.[0-9][0-9_]*)?(?:[eE][+-]?[0-9_]+)?\w*')
RAW_STRING = re.compile(r'(?:b|c)?r(#*)"')
QUOTED = re.compile(r'(?:b|c)?"(?:[^"\\]|\\.)*"', re.S)
CHARACTER = re.compile(r"b?'(?:[^'\\]|\\(?:u\{[^}]*\}|x..|.))'", re.S)
WORD = re.compile(r'(?:r#)?[^\W\d]\w*')

class Token:
    __slots__ = ('kind', 'text', 'start', 'end')
    def __init__(self, kind, text, start):
        self.kind, self.text, self.start, self.end = kind, text, start, start + len(text)
    def __repr__(self):
        return '%s@%d' % (self.text[:20], self.start)

class Refused(Exception):
    def __init__(self, at, why):
        self.at, self.why = at, why

def after_space(text, at):
    while at < len(text):
        if text[at].isspace():
            at += 1
        elif text.startswith('//', at):
            at = text.find('\n', at)
            at = len(text) if at < 0 else at
        elif text.startswith('/*', at):
            depth, start = 0, at
            while True:
                found = re.compile(r'/\*|\*/').search(text, at)
                if not found:
                    raise Refused(start, 'a comment with no end')
                depth += 1 if found.group() == '/*' else -1
                at = found.end()
                if depth == 0:
                    break
        else:
            break
    return at

def token_at(text, at, before):
    raw = RAW_STRING.match(text, at)
    if raw:
        end = text.index('"' + raw.group(1), raw.end()) + 1 + len(raw.group(1))
        return Token('literal', text[at:end], at)
    for kind, pattern in [('literal', QUOTED), ('literal', CHARACTER), ('word', WORD)]:
        found = pattern.match(text, at)
        if found:
            return Token(kind, found.group(), at)
    if text[at] == "'":
        found = WORD.match(text, at + 1)
        if found:
            return Token('lifetime', "'" + found.group(), at)
    if text[at].isdigit():
        # In `pair.0.1`, there are two fields and no float.
        pattern = re.compile(r'[0-9]+') if before and before.text == '.' else NUMBER
        return Token('number', pattern.match(text, at).group(), at)
    for mark in PUNCTUATION:
        if text.startswith(mark, at):
            return Token('mark', mark, at)
    return Token('mark', text[at], at)

# The end of the antt text whose brace is at `at`. Its comments go from `--` to the end of the line, or are in {- -}.
def antt_end(text, at):
    start, depth = at, 0
    while at < len(text):
        if text.startswith('{-', at):
            at = text.index('-}', at) + 2
        elif text.startswith('--', at):
            at = text.index('\n', at)
        elif text[at] == '"':
            at = QUOTED.match(text, at).end()
        else:
            depth += {'{': 1, '}': -1}.get(text[at], 0)
            at += 1
            if depth == 0:
                return at
    raise Refused(start, 'antt text with no end')

# This follows Finder in compiler/syntax/expand/src/antt_text.rt, name by name. An antt text is one token.
def tokens_of(text):
    tokens, at, after, depth, header = [], 0, 'Other', 0, None
    while True:
        at = after_space(text, at)
        if at >= len(text):
            return tokens
        token = token_at(text, at, tokens[-1] if tokens else None)
        if token.text == '{' and after in ('Keyword', 'Ghost', 'Opening'):
            tokens.append(Token('antt', text[at:antt_end(text, at)], at))
            at, after = tokens[-1].end, 'Text'
            continue
        tokens.append(token)
        at, spelling, was, is_name = token.end, token.text, after, token.kind == 'word' and token.text not in KEYWORDS
        is_in_header = header == depth
        if was == 'Fn' and (is_name or spelling == '$'):
            header = depth
        elif is_in_header and spelling in (';', '{', '}', ')', ']'):
            header = None
        if spelling in OPENING:
            depth += 1
        elif spelling in CLOSING:
            depth -= 1
        if spelling == '$':
            after = 'Dollar'
        elif was == 'Dollar' and is_name:
            after = 'Other'
        elif spelling == 'prove' and was not in ('Keyword', 'Ghost'):
            after = 'Prove'
        elif spelling == '!' and was == 'Prove':
            after = 'Opening'
        elif spelling == ':' and was == 'GhostName':
            after = 'Opening'
        elif spelling in ('->', ':', '::', '+', '&', 'const', 'dyn', 'impl', 'mut'):
            after = 'Prefix'
        elif was == 'Prefix' and is_name:
            after = 'Other'
        elif spelling == 'fn':
            after = 'Fn'
        elif spelling in ('ensures', 'requires'):
            after = 'Keyword'
        elif spelling in ('always', 'canceled', 'panics_only_if', 'spec', 'total_if') and (
                is_in_header or len(tokens) > 1 and (tokens[-2].text in ('|', '||') or tokens[-2].kind == 'antt')):
            # Finder is for macros, and leaves out the clauses of a closure, which follow its parameters.
            after = 'Keyword'
        elif spelling == 'for' and is_in_header:
            after = 'For'
        elif was == 'For' and token.kind == 'literal':
            after = 'Opening'
        elif spelling == 'ghost' and was != 'Dollar':
            after = 'Ghost'
        elif spelling == '*' and was == 'Keyword':
            after = 'Keyword'
        elif spelling == '=' and was in ('GhostName', 'Text'):
            after = 'Opening'
        elif is_name and was == 'Keyword':
            after = 'Opening'
        elif is_name and was == 'Ghost':
            after = 'GhostName'
        else:
            after = 'Other'

# ---- One file

class File:
    def __init__(self, path, name, is_root, checks, is_rust, renames=()):
        self.path, self.name, self.checks, self.edits, self.counts = path, name, checks, [], {}
        self.text = open(path, encoding='utf-8').read()
        for old, new in renames:
            self.text = self.text.replace(old, new)
        self.by_hand = []
        for old, new, why in HAND.get(name, []):
            if self.text.count(old) != 1:
                sys.exit('error: %s should have this once: %s' % (name, old))
            self.text = self.text.replace(old, new)
            self.by_hand.append((old, new, why))
        self.tokens = tokens_of(self.text)
        self.gone = [False] * len(self.tokens)
        self.match_brackets()
        self.modules = []
        self.is_rust = is_rust or path.endswith('.rs')
        self.drop_clauses()
        self.drop_attributes()
        self.is_checked = checks == 'rust' or self.is_rust
        self.drop_impls()
        self.drop_generics()
        self.drop_bounds()
        self.map_paths()
        if math == 'rattle':
            self.map_math()
        if is_root:
            self.wrap_main()
        if not self.is_checked:
            self.drop_checks()
        self.find_modules(is_root)

    def match_brackets(self):
        self.pair, open_ones = {}, []
        for index, token in enumerate(self.tokens):
            if token.kind == 'mark' and token.text in OPENING:
                open_ones.append(index)
            elif token.kind == 'mark' and token.text in CLOSING:
                first = open_ones.pop() if open_ones else None
                if first is None or OPENING[self.tokens[first].text] != token.text:
                    raise Refused(token.start, 'a bracket that matches none')
                self.pair[first], self.pair[index] = index, first
        if open_ones:
            raise Refused(self.tokens[open_ones[-1]].start, 'a bracket with no end')

    def is_at(self, index, *spellings):
        return all(0 <= index + k < len(self.tokens) and not self.gone[index + k] and self.tokens[index + k].text == it
                   for k, it in enumerate(spellings) if it is not None)

    def kind(self, index):
        return self.tokens[index].kind if 0 <= index < len(self.tokens) else ''

    def next(self, index):
        index += 1
        while index < len(self.tokens) and self.gone[index]:
            index += 1
        return index

    def before(self, index):
        index -= 1
        while index >= 0 and self.gone[index]:
            index -= 1
        return index

    # Drops the tokens from `first` up to `end`. The lines that they took stay, so that rustc names the source's.
    def drop(self, first, end, why):
        if first >= end:
            return
        start, stop = self.tokens[first].start, self.tokens[end - 1].end
        self.replace(start, stop, '\n' * self.text.count('\n', start, stop), why)
        self.gone[first:end] = [True] * (end - first)

    def replace(self, start, stop, new, why):
        self.edits.append((start, stop, new))
        self.counts[why] = self.counts.get(why, 0) + 1

    # Every antt text, with the words that lead to it.
    def drop_clauses(self):
        for index, token in enumerate(self.tokens):
            if token.kind != 'antt' or self.gone[index]:
                continue
            first, end, why = index - 1, index + 1, 'clause'
            at = lambda k, *words: self.tokens[k].text in words
            if at(first, '!'):
                first, why = first - 1, 'prove!'
                end += self.is_at(end, ';')
            elif self.tokens[first].kind == 'literal':
                first, why = first - 1, 'machine code'
                asm = first
                while not at(asm, 'asm'):
                    asm -= 1
                self.drop(asm, asm + 1, 'asm')
            elif at(first, 'ghost'):
                why = 'ghost block'
                end += self.is_at(end, ';')
            elif at(first, ':', '='):
                first, why = first - 2, 'ghost field, member or parameter'
                if self.is_at(end, '=') and self.kind(end + 1) == 'antt':
                    end += 2
                end += self.is_at(end, ';') or self.is_at(end, ',')
            else:
                first -= self.tokens[first].kind == 'word' and self.tokens[first - 1].text in (
                    'requires', 'ensures', 'always', 'canceled', 'panics_only_if', 'spec', 'total_if', '*')
                first -= at(first, '*')
            self.drop(first, end, why)

    def drop_attributes(self):
        for index in range(len(self.tokens)):
            if not self.is_at(index, '#') or self.gone[index]:
                continue
            opening = index + 1 + self.is_at(index + 1, '!')
            if not self.is_at(opening, '['):
                continue
            end, name = self.pair[opening] + 1, self.tokens[opening + 1].text
            if name == 'dialect':
                self.is_rust = self.tokens[opening + 3].text == 'Rust'
            if name in GHOST_ATTRIBUTES:
                self.drop(index, end, 'attribute ' + name)
            elif name == 'derive':
                kept = [k for k in range(opening + 3, end - 2) if self.tokens[k].text not in (',', 'Drop')]
                if not kept:
                    self.drop(index, end, 'derive(Drop)')
                for k in range(opening + 3, end - 2) if kept else []:
                    if self.tokens[k].text == 'Drop':
                        self.drop(k, k + 1 + self.is_at(k + 1, ','), 'derive(Drop)')

    # The index after the `>` of the `<` at `index`.
    def after_angles(self, index):
        depth, at = 0, index
        while at < len(self.tokens):
            text = self.tokens[at].text
            if text in OPENING and self.kind(at) == 'mark':
                at = self.pair[at]
            depth += {'<': 1, '>': -1, '>>': -2}.get(text, 0) if self.kind(at) == 'mark' else 0
            at += 1
            if depth <= 0:
                return at
        raise Refused(self.tokens[index].start, 'a < with no end')

    def drop_impls(self):
        for index in range(len(self.tokens)):
            if not self.is_at(index, 'impl') or self.gone[index]:
                continue
            at = index + 1
            if self.is_at(at, '<'):
                at = self.after_angles(at)
            while self.kind(at) == 'word' and self.is_at(at + 1, '::'):
                at += 2
            if self.kind(at) != 'word' or self.tokens[at].text not in GHOST_TRAITS | {'Drop'}:
                continue
            name, at = self.tokens[at].text, at + 1
            if self.is_at(at, '<'):
                at = self.after_angles(at)
            if not self.is_at(at, 'for'):
                continue
            while not self.is_at(at, '{'):
                at += 1
            if name == 'Drop':
                # `fn drop(&mut self);` says that there is no destructor.
                closing = [k for k in range(at, self.pair[at]) if self.is_at(k, ';') and self.pair.get(k - 1, 0) > at]
                if closing and all(self.tokens[k].text != '{' for k in range(at + 1, self.pair[at])):
                    self.drop(index - self.is_at(index - 1, 'unsafe'), self.pair[at] + 1, 'impl with no destructor')
                continue
            self.drop(index - self.is_at(index - 1, 'unsafe'), self.pair[at] + 1, 'impl of ' + name)

    # `level l` in generics, and `logic l` and `l >= 1` in a `where`, which may lack that word.
    def drop_generics(self):
        for index in range(len(self.tokens)):
            if self.gone[index]:
                continue
            if self.is_at(index, 'level') and self.kind(index + 1) == 'word' and (
                    self.is_at(index - 1, '<') or self.is_at(index - 1, ',')) and (
                    self.is_at(index + 2, '>') or self.is_at(index + 2, ',')):
                self.drop(index, index + 2 + self.is_at(index + 2, ','), 'level parameter')
            elif self.is_at(index, 'logic') and self.kind(index + 1) == 'word' and (
                    self.is_at(index + 2, ',') or self.is_at(index + 2, '{') or self.is_at(index + 2, ';')
                    or index + 2 < len(self.tokens) and self.gone[index + 2] or self.is_at(index + 2, 'logic')):
                self.drop(index, index + 2 + self.is_at(index + 2, ','), 'logic')
        for index in range(len(self.tokens)):
            if not self.is_at(index, 'where'):
                continue
            at, is_first = index + 1, True
            while at < len(self.tokens) and not self.is_at(at, '{') and not self.is_at(at, ';'):
                if is_first and self.kind(at) == 'word' and self.is_at(at + 1, '>='):
                    self.drop(at, at + 3 + self.is_at(at + 3, ','), 'level bound')
                    at += 3
                    continue
                is_first = self.is_at(at, ',') or self.gone[at]
                at = self.pair[at] + 1 if at in self.pair else at + 1

    def drop_bounds(self):
        for index in range(len(self.tokens)):
            if self.gone[index] or self.kind(index) != 'word' or self.tokens[index].text not in GHOST_BOUNDS:
                continue
            end = self.after_angles(index + 1) if self.is_at(index + 1, '<') else index + 1
            if self.is_at(index - 1, '+'):
                self.drop(index - 1, end, 'bound')
            elif self.is_at(index - 1, ':'):
                self.drop(index, end + self.is_at(end, '+'), 'bound')

    # Imports and other paths of the library. A `use` is written anew if one of its names changes.
    def map_paths(self):
        index, modules = 0, {}
        while index < len(self.tokens):
            if self.gone[index]:
                index += 1
            elif self.is_at(index, 'use') and not self.is_at(index + 1, '<'):
                end = index
                while not self.is_at(end, ';'):
                    end += 1
                leaves = self.leaves_of(index + 1, end)
                mapped = [(self.in_library(path), alias) for path, alias in leaves]
                modules.update({alias or path.rpartition('::')[2]: path for path, alias in leaves
                                if path.partition('::')[0] in ('core', 'alloc', 'std')})
                if [path for path, _ in mapped] != [path for path, _ in leaves]:
                    first = index
                    if self.is_at(first - 1, 'pub'):
                        first -= 1
                    elif self.is_at(first - 1, ')') and self.is_at(self.pair[first - 1] - 1, 'pub'):
                        first = self.pair[first - 1] - 1
                    public = self.text[self.tokens[first].start:self.tokens[index].start]
                    lines = self.text.count('\n', self.tokens[first].start, self.tokens[end].end)
                    new = ' '.join('%suse %s%s;' % (public, path, ' as ' + alias if alias else '')
                                   for path, alias in mapped if path)
                    self.replace(self.tokens[first].start, self.tokens[end].end, new + '\n' * lines, 'import')
                    self.gone[first:end + 1] = [True] * (end + 1 - first)
                index = end + 1
            elif (self.tokens[index].text in ('core', 'alloc', 'std') or self.tokens[index].text in modules) \
                    and self.is_at(index + 1, '::') and not self.is_at(index - 1, '::'):
                # `thread::join` stands for `std::thread::join` after `use std::thread;`.
                end, best = index + 1, None
                first = modules.get(self.tokens[index].text, self.tokens[index].text)
                while self.is_at(end, '::') and self.kind(end + 1) == 'word':
                    end += 2
                    path = first + ''.join(it.text for it in self.tokens[index + 1:end])
                    if self.in_library(path) != path:
                        best = end, self.in_library(path)
                if best:
                    self.replace(self.tokens[index].start, self.tokens[best[0] - 1].end, best[1], 'path')
                index = end
            else:
                index += 1

    # `x.sin()` and `f64::sin(x)`
    def map_math(self):
        for index, token in enumerate(self.tokens):
            if token.text in MATH_METHODS and not self.gone[index] and self.is_at(index + 1, '(') and (
                    self.is_at(index - 1, '.') or self.is_at(index - 2, 'f64', '::') or self.is_at(index - 2, 'f32', '::')):
                self.replace(token.start, token.end, 'rattle_' + token.text, 'elementary function')

    # Rattle's `main` may give the exit code as a number.
    def wrap_main(self):
        for index in range(len(self.tokens)):
            if self.is_at(index, 'fn', 'main', '(', ')', '->', 'u8'):
                self.replace(self.tokens[index].start, self.tokens[index + 5].end,
                             'fn main() -> std::process::ExitCode { program().into() } fn program() -> u8', 'main')

    def leaves_of(self, first, end):
        leaves, prefix, at = [], '', first
        while at < end:
            if self.is_at(at, '{'):
                part = at + 1
                while part < self.pair[at]:
                    stop = part
                    while stop < self.pair[at] and not self.is_at(stop, ','):
                        stop = self.pair[stop] + 1 if self.is_at(stop, '{') else stop + 1
                    for path, alias in self.leaves_of(part, stop):
                        leaves.append((prefix[:-2] if path == 'self' else prefix + path, alias))
                    part = stop + 1
                return leaves
            if self.is_at(at, 'as'):
                return [(prefix, self.tokens[at + 1].text)]
            prefix += self.tokens[at].text
            at += 1
        return [(prefix, None)]

    def in_library(self, path):
        first, _, rest = path.partition('::')
        return LIBRARY.get(rest, path) if first in ('core', 'alloc', 'std') else path

    # An index follows a value. A `const` can't call what the shim has, and rustc checks those itself.
    def drop_checks(self):
        index = 0
        while index < len(self.tokens):
            if self.is_at(index, 'const') or self.is_at(index, 'static'):
                at = index + 1
                if self.is_at(at, 'fn') or self.is_at(at, 'unsafe'):
                    while not self.is_at(at, '{') and not self.is_at(at, ';'):
                        at = self.pair[at] + 1 if at in self.pair else at + 1
                    index = self.pair.get(at, at) + 1
                    continue
                if self.kind(at) == 'word' and self.is_at(at + 1, ':') and not self.is_in_generics(index):
                    while not self.is_at(at, ';'):
                        at = self.pair[at] + 1 if at in self.pair else at + 1
                    index = at + 1
                    continue
            if self.is_at(index, '#') and (self.is_at(index + 1, '[') or self.is_at(index + 1, '!', '[')):
                index = self.pair[index + 1 + self.is_at(index + 1, '!')] + 1
                continue
            before = self.before(index)
            if self.is_at(index, '[') and before >= 0 and (
                    self.kind(before) == 'word' and self.tokens[before].text not in KEYWORDS
                    or self.kind(before) in ('mark', 'number') and (self.tokens[before].text in (')', ']', '?')
                                                                    or self.is_at(before - 1, '.'))):
                closing = self.tokens[self.pair[index]]
                self.replace(self.tokens[index].end, self.tokens[index].end, 'Ix(', 'index')
                self.edits.append((closing.start, closing.start, ')'))
            elif self.is_at(index, '.') and self.is_at(index + 2, '(') \
                    and self.tokens[index + 1].text in ('split_at', 'split_at_mut'):
                name = self.tokens[index + 1]
                self.replace(name.start, name.end, name.text.replace('split', 'cut'), name.text)
            index += 1

    # In `<const N: usize>`, no `;` ends it.
    def is_in_generics(self, index):
        return self.is_at(index - 1, '<') or self.is_at(index - 1, ',')

    # Each module's own names come before those of the shim's prelude, as before the standard one.
    def find_modules(self, is_root):
        import_shim = 'use ::shim::prelude::*; '
        depth = 0
        for index, token in enumerate(self.tokens):
            if token.kind == 'mark' and token.text in OPENING:
                depth += 1
            elif token.kind == 'mark' and token.text in CLOSING:
                depth -= 1
            if self.gone[index] or not self.is_at(index, 'mod') or self.kind(index + 1) != 'word':
                continue
            if self.is_at(index + 2, ';') and depth == 0:
                self.modules.append(self.tokens[index + 1].text)
            elif self.is_at(index + 2, '{'):
                self.edits.append((self.tokens[index + 2].end, self.tokens[index + 2].end, ' ' + import_shim))
        first = 0
        while self.is_at(first, '#', '!') or first < len(self.tokens) and self.gone[first]:
            first = first + 1 if self.gone[first] else self.pair[first + 2] + 1
        start = self.tokens[first].start if first < len(self.tokens) else len(self.text)
        # A doc comment belongs to the item that it stands before.
        start = self.before_docs(start)
        self.edits.append((start, start, import_shim))
        if is_root:
            self.edits.append((0, 0, '#![feature(portable_simd)] #![allow(warnings)] '))

    def before_docs(self, start):
        lines = self.text[:start].split('\n')
        at, last = len(lines) - 1, len(lines) - 1
        while at > 0 and (lines[at - 1].strip() == '' or lines[at - 1].strip().startswith('//')) \
                and not lines[at - 1].strip().startswith('//!'):
            at -= 1
            if lines[at].strip().startswith('///'):
                last = at
        return start if last == len(lines) - 1 else sum(len(it) + 1 for it in lines[:last])

    def result(self):
        text, parts, at = self.text, [], 0
        for start, stop, new in sorted(self.edits, key=lambda it: (it[0], -it[1])):
            # What lies in a part that is gone needs no change.
            if start < at and stop <= at:
                continue
            if start < at:
                raise Refused(start, 'two changes of one place')
            parts += [text[at:start], new]
            at = stop
        return ''.join(parts + [text[at:]])

# ---- The build files, as build-target.py reads them

LIBRARY_CRATES = ('core', 'os', 'access', 'heap', 'global', 'alloc', 'std')
packages, defines, math, heap = {}, {}, 'rattle', 'rattle'

def rules_of(package):
    if package in packages:
        return packages[package]
    rules = packages[package] = {}
    code = open(os.path.join(package, 'BUILD.bazel')).read()

    def recorder(kind):
        def record(*_, **arguments):
            if 'name' in arguments:
                rules[arguments['name']] = dict(arguments, kind=kind)
            return ''
        return record
    def select(branches):
        chosen = {value.replace('-', '_') for value in defines.values()}
        for name, value in branches.items():
            if name.rpartition(':')[2] in chosen:
                return value
        return branches.get('//conditions:default')
    def files_like(patterns, **_):
        top = pathlib.Path(package)
        return sorted({str(it.relative_to(top)) for pattern in patterns for it in top.glob(pattern) if it.is_file()})

    names = {name: None for loaded in re.findall(r'^load\((.*?)\)', code, re.M | re.S) for name in re.findall(r'"([A-Z][A-Z_]*)"', loaded)}
    names.update({name: recorder(name) for name in re.findall(r'\b([A-Za-z_]\w*)\(', code) if not hasattr(builtins, name)})
    names.update({'__builtins__': builtins, 'glob': files_like, 'select': select})
    exec(compile(code, package + '/BUILD.bazel', 'exec'), names)
    return rules

def rule_at(label, package=''):
    at, _, name = label.partition(':')
    at = at[2:] if at.startswith('//') else package
    name = name or os.path.basename(at)
    rule = rules_of(at).get(name)
    if not rule:
        sys.exit('error: there is no //%s:%s' % (at, name))
    if rule['kind'] == 'alias':
        return rule_at(rule['actual'], at)
    return at, name, rule

# Each crate once, after those that it uses: its place, its root file, the names of those, and its rule.
crates = {}
def add(label, package=''):
    at, name, rule = rule_at(label, package)
    if at.startswith('library/') and name in LIBRARY_CRATES:
        return None
    short = name.partition('.')[0]
    if short in crates:
        if crates[short][0] != (at, name):
            sys.exit('error: two crates are named %s' % short)
        return short
    below = [it for it in (add(it, at) for it in rule.get('deps') or []) if it]
    stem = 'src/lib' if rule['kind'] == 'rattle_library' else 'src/main'
    roots = [os.path.join(at, it) for it in ([rule['root']] if rule.get('root') else [stem + '.rs', stem + '.rt'])]
    root = next((it for it in roots if os.path.exists(it)), None)
    if not root:
        sys.exit('error: //%s:%s has no %s' % (at, name, roots[-1]))
    crates[short] = ((at, name), root, below, rule)
    return short

# ---- A crate's files, from its root

def convert(path, output, is_root, checks, is_rust, done, renames=()):
    try:
        file = File(path, path, is_root, checks, is_rust, renames)
        result = file.result()
    except Refused as error:
        text = open(path, encoding='utf-8').read()
        sys.exit('error: %s:%d: %s' % (path, text.count('\n', 0, error.at) + 1, error.why))
    os.makedirs(os.path.dirname(output), exist_ok=True)
    with open(output, 'w', encoding='utf-8') as out:
        out.write(result)
    done.append(file)
    folder = os.path.dirname(path) if is_root or os.path.basename(path) == 'mod.rs' else os.path.splitext(path)[0]
    to = os.path.dirname(output) if is_root or os.path.basename(path) == 'mod.rs' else os.path.splitext(output)[0]
    for module in file.modules:
        found = [it for it in ('%s.rt' % module, '%s.rs' % module, '%s/mod.rs' % module) if os.path.exists(os.path.join(folder, it))]
        if len(found) != 1:
            sys.exit('error: %s has a module %s, for which there are %d files' % (path, module, len(found)))
        convert(os.path.join(folder, found[0]), os.path.join(to, os.path.splitext(found[0])[0] + '.rs'), False, checks, file.is_rust, done, renames)

# The files of MATH, in `folder`. A trait's methods are as visible as the trait.
def convert_math(folder, checks, sources):
    by_hand = []
    for name, trait in MATH.items():
        path, renames = 'library/core/src/num/elementary/%s.rt' % name, list(MATH_PATHS)
        if trait:
            renames += [('impl %s {' % it, 'impl crate::elementary::%s for %s {' % (trait, it)) for it in ('f64', '$T')]
            renames += [('pub fn %s(self' % it, 'fn rattle_%s(self' % it) for it in MATH_METHODS]
        output = os.path.join(folder, name + '.rs')
        os.makedirs(os.path.dirname(output), exist_ok=True)
        with open(output, 'w', encoding='utf-8') as out:
            file = File(path, path, False, checks, False, renames)
            out.write(file.result())
        sources.append(path)
        by_hand += [(path,) + it for it in file.by_hand]
    return by_hand

BUILD = '''#!/bin/bash
# Builds %(label)s with rustc: ./build.sh [OUTPUT], by default ./%(program)s.
# RUSTC is the compiler, a nightly one for std::simd, and RUSTFLAGS_MORE has further flags for each crate.
# With OVERFLOW_CHECKS=off, no crate tests integers for overflow. By default those of the Rust dialect do, as in Rattle.
set -euo pipefail
cd "$(dirname "$0")"
output=${1:-%(program)s}
flags="--edition 2024 -C opt-level=3 -C target-cpu=native -C codegen-units=1 -C panic=abort ${RUSTFLAGS_MORE:-}"
mkdir -p libraries
crate() {
  ${RUSTC:-rustc} $flags --crate-name "$1" -L dependency=libraries "${@:2}"
}
'''

def main():
    global tree, math, heap
    words, named, checks = sys.argv[1:], [], 'rattle'
    here_shim = os.path.join(here, 'shim')
    while words:
        word = words.pop(0)
        if word == '--checks' and words and words[0] in ('rattle', 'rust'):
            checks = words.pop(0)
        elif word == '--define' and words:
            name, _, value = words.pop(0).partition('=')
            defines[name] = value
        elif word == '--math' and words and words[0] in ('rattle', 'system'):
            math = words.pop(0)
        elif word == '--heap' and words and words[0] in ('rattle', 'system'):
            heap = words.pop(0)
        elif word == '--tree' and words:
            tree = os.path.realpath(words.pop(0))
        elif word.startswith('-'):
            named = []
            break
        else:
            named.append(word)
    if len(named) != 2:
        sys.exit('usage: to-rust.py [--checks rattle|rust] [--define NAME=VALUE] [--math rattle|system] [--heap rattle|system] [--tree DIR] LABEL FOLDER')
    label, folder = named[0], os.path.realpath(named[1])
    os.chdir(tree)
    program = add(label)

    script = BUILD % {'label': label, 'program': program}
    script += "crate shim --crate-type rlib --out-dir libraries%s %s\n" % (
        " --cfg 'checks=\"%s\"'" % checks, 'src/shim/lib.rs')
    changes, by_hand, sources = {}, [], []
    os.makedirs(os.path.join(folder, 'src/shim'), exist_ok=True)
    for name in os.listdir(here_shim):
        with open(os.path.join(here_shim, name)) as source, open(os.path.join(folder, 'src/shim', name), 'w') as out:
            out.write(source.read())
    by_hand += convert_math(os.path.join(folder, 'src/shim/elementary'), checks, sources)
    if heap == 'rattle':
        done, to = [], os.path.join(folder, 'src/rattle_heap')
        convert('library/heap/src/lib.rt', os.path.join(to, 'lib.rs'), True, checks, False, done, HEAP_PATHS)
        with open(os.path.join(here_shim, 'host.rs')) as source, open(os.path.join(to, 'host.rs'), 'w') as out:
            out.write(source.read())
        with open(os.path.join(to, 'lib.rs'), 'a') as out:
            out.write('\nmod host;\n')
        script += "crate rattle_heap --crate-type rlib --out-dir libraries -C overflow-checks=off -A dangerous_implicit_autorefs -Z crate-attr='feature(thread_local)' " \
            "--extern shim=libraries/libshim.rlib src/rattle_heap/lib.rs\n"
        sources += [file.name for file in done]
        by_hand += [(file.name,) + it for file in done for it in file.by_hand]

    for short, ((at, _), root, below, rule) in crates.items():
        done = []
        stem = os.path.splitext(os.path.basename(root))[0]
        convert(root, os.path.join(folder, 'src', short, stem + '.rs'), True, checks, False, done)
        sources += [os.path.join(at, 'BUILD.bazel')] + [file.name for file in done]
        dialects = {file.is_rust for file in done}
        if len(dialects) == 2:
            print('note: the crate %s has modules in both dialects. rustc checks overflow in a whole crate or not at all, '
                  'so here it does not in %s' % (short, ', '.join(it.name for it in done if it.is_rust)), file=sys.stderr)
        overflow = '${OVERFLOW_CHECKS:-on}' if dialects == {True} else 'off'
        for file in done:
            by_hand += [(file.name,) + it for it in file.by_hand]
            for why, count in file.counts.items():
                changes[why] = changes.get(why, 0) + count
        script += 'crate %s %s-C overflow-checks=%s%s%s %s\n' % (
            short, '--crate-type bin -C lto=fat -o "$output" ' if short == program else '--crate-type rlib --out-dir libraries ',
            overflow, ''.join(" --cfg 'feature=\"%s\"'" % it for it in rule.get('crate_features', [])),
            ''.join(' --extern %s=libraries/lib%s.rlib' % (it, it) for it in ['shim'] + below) + (
                ' -Z unstable-options --extern force:rattle_heap=libraries/librattle_heap.rlib'
                if heap == 'rattle' and short == program else ''), 'src/%s/%s.rs' % (short, stem))
    with open(os.path.join(folder, 'build.sh'), 'w') as out:
        out.write(script)
    os.chmod(os.path.join(folder, 'build.sh'), 0o755)
    with open(os.path.join(folder, 'changes.txt'), 'w') as out:
        out.write('By hand:\n')
        for name, old, new, why in by_hand:
            out.write('  %s: %s became %s, because %s\n' % (name, old, new, why))
        out.write('By rule:\n')
        for why, count in sorted(changes.items()):
            out.write('  %5d %s\n' % (count, why))
    with open(os.path.join(folder, 'sources.txt'), 'w') as out:
        out.write(''.join(it + '\n' for it in sources))
    print('%s: %d crates in %s' % (label, len(crates), folder), file=sys.stderr)

main()
