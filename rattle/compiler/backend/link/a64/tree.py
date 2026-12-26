#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# tree.py TREE: makes the linker in TREE, which bootstrap/proof-a64/tree.sh made, the one of a compiler that only
# writes A64 code for macOS. Then TREE/bootstrap/darwin/prove.py proves //compiler/backend/link/macho and
# //compiler/backend/link there. What `link` promises there is in specs/Memory.antt, under `IsProgram`.
#
# The files beside this one are added, or take the place of those with the same path. The other changes are below:
# the pages, the place of the first item, and what leaves the crate because only Linux needs it.

import os, re, shutil, sys

here = os.path.dirname(os.path.realpath(__file__))
tree = os.path.realpath(sys.argv[1])
link = os.path.join(tree, 'compiler/backend/link')
model = os.path.join(tree, 'compiler/backend/refinement/darwin/file/src')
if not os.path.isdir(os.path.join(tree, 'bootstrap/proof-a64')) or tree == os.path.realpath(os.path.join(here, '../../../..')):
    sys.exit('tree.py: ' + tree + ' is not a tree of tree.sh')

def edit(path, *pairs):
    with open(os.path.join(tree, path)) as f: text = f.read()
    for count, old, new in pairs:
        if text.count(old) != count: sys.exit('tree.py: %s has %d times, not %d: %s' % (path, text.count(old), count, old))
        text = text.replace(old, new)
    with open(os.path.join(tree, path), 'w') as f: f.write(text)

def between(path, start, end, new=''):
    with open(os.path.join(tree, path)) as f: text = f.read()
    if text.count(start) != 1 or text.count(end, text.index(start)) < 1: sys.exit('tree.py: %s: %s' % (path, start))
    at = text.index(start)
    text = text[:at] + new + text[text.index(end, at):]
    with open(os.path.join(tree, path), 'w') as f: f.write(text)

def cut(path, start):
    """Leaves out all from `start` on."""
    with open(os.path.join(tree, path)) as f: text = f.read()
    if text.count(start) != 1: sys.exit('tree.py: %s: %s' % (path, start))
    with open(os.path.join(tree, path), 'w') as f: f.write(text[:text.index(start)].rstrip() + '\n')

L = 'compiler/backend/link/'

# ---- The libraries

edit('compiler/BUILD.bazel', (1, '''        "//compiler/backend/refinement/model/process": "RattleX86Process",
    },
    visibility = ["//visibility:public"],
)

rattle_logic(
    name = "logic",''', '''        "//compiler/backend/refinement/model/process": "RattleX86Process",
        "//a64-model": "A64",
        "//a64-model/macos": "MacOS",
    },
    visibility = ["//visibility:public"],
)

rattle_logic(
    name = "logic",'''))
known = "    if label == '//a64-model': return '../a64-model/a64/antt/A64'\n"
edit('bootstrap/darwin/prove.py', (1, known, known + "    if label == '//a64-model/macos': return '../a64-model/macos/antt/MacOS'\n"))

edit(L + 'BUILD.bazel', (1, '        "//compiler/backend/link/macho",\n', '        "//compiler/backend/link/macho",\n        "//compiler/backend/link/sha256",\n'))

# ---- Files

for folder, _, files in os.walk(here):
    for name in files:
        if name.endswith(('.antt', '.rt')):
            to = os.path.join(link, os.path.relpath(os.path.join(folder, name), here))
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copyfile(os.path.join(folder, name), to)
shutil.rmtree(os.path.join(link, 'a64'))

# What refinement/darwin/file proves of the crate macho.
modules = {'Image': 'Image', 'Sha256': 'Lemmas.Mac.Sha256', 'Plain': 'Lemmas.Mac.Plain', 'Loads': 'Lemmas.Mac.Loads'}
os.makedirs(os.path.join(link, 'lemmas/Mac'), exist_ok=True)
for name, to in modules.items():
    with open(os.path.join(model, name + '.antt')) as f: text = f.read()
    text = re.sub(r'\bRattleDarwinFile\.(\w+)', lambda it: 'Rattle.link.specs.' + modules[it[1]], text)
    at = 'specs/Image.antt' if to == 'Image' else 'lemmas/Mac/%s.antt' % name
    with open(os.path.join(link, at), 'w') as f: f.write(text)

for name in ['lemmas/Loadable.antt', 'lemmas/Mapping.antt', 'lemmas/Parsing.antt']: os.remove(os.path.join(link, name))
edit(L + 'specs/Lemmas.antt', (1, 'pub mod Loadable\n', ''), (1, 'pub mod Mapping\n', 'pub mod Mac\n'), (1, 'pub mod Parsing\n', ''))
edit(L + 'specs/Lib.antt', (1, 'pub mod Loading\n', 'pub mod Image\npub mod Loading\n'),
    (1, '''-- `link` adds what `Stubs` says. Then it succeeds exactly when `Link` says, and the file loads as
-- `Memory` says.
''', '''-- If `link` gives a file, the objects meet `Link`, and the file loads as `Memory` says. No stub is ever added.
'''),
    (1, 'the parts of the file that Linux ignores,\n-- such as the symbol table.', "when a file is refused for its size,\n-- an alignment or the runtime's list of names."))
edit(L + 'specs/Internal.antt', (1, 'pub mod Layout\n', 'pub mod Layout\npub mod Maps\n'))

# ---- Pages of 16 KiB, of which the second has the slots

edit(L + 'specs/Link.antt',
    (1, "-- These two lie on Linux's stack. No", "-- On Linux these two lie on the stack. No"),
    (1, "  -- Linux also needs room to load the file at an aligned address. The limit allows for a page.\n", "  -- Upstream leaves room to load the file at an aligned address. `macho` refuses more than a page.\n"),
    (1, '-- The items, a page of headers, and a page of padding for each section.', '-- The items, a page of headers, one of slots, and a page of padding for each section.'),
    (1, 'definitions_of objects) + 8 * 4096', 'definitions_of objects) + 9 * 16384'),
    (1, 'MAX_IMAGE_BYTES - 8 * 4096', 'MAX_IMAGE_BYTES - 9 * 16384'))
edit(L + 'specs/Internal/Sections.antt',
    (1, '(size / 4096 + 1) * 4096', '(size / 16384 + 1) * 16384'),
    (1, 'let pointers : ℕ = 4096 in', 'let pointers : ℕ = 32768 in'),
    (1, 'total + 8 * 4096', 'total + 9 * 16384'))
edit(L + 'src/section.rt',
    (1, '//! The executable\'s sections. Each one starts on a new page, after a page of headers.', '//! The executable\'s sections. Each one starts on a new page, after a page of headers and one of slots.'),
    (1, '/// A page of headers, and a page of padding for each section.\nconst OVERHEAD_BYTES: u64 = 8 * PAGE_BYTES;', '/// A page of headers, one of slots, and a page of padding for each section.\nconst OVERHEAD_BYTES: u64 = 9 * aarch64::PAGE_BYTES;'),
    (1, '        if aarch64::is_chosen() {\n            return self.start_in_image(section);\n        }\n        let pointers = PAGE_BYTES;', '        let pointers = macho::CONSTANTS;'),
    (1, '        if aarch64::is_chosen() {\n            return self.padded_image();\n        }\n', ''),
    (1, '    ensures { result ≡ (size / PAGE_BYTES + 1) * PAGE_BYTES }\n{\n    if aarch64::is_chosen() {\n        return in_image_pages(size);\n    }\n    (size / PAGE_BYTES + 1) * PAGE_BYTES', '    ensures { result ≡ (size / 16384 + 1) * 16384 }\n{\n    (size / aarch64::PAGE_BYTES + 1) * aarch64::PAGE_BYTES'))
between(L + 'src/section.rt', '    /// The same for AArch64 code for macOS, whose pages are larger.', '    pub fn end(&self')
between(L + 'src/section.rt', '\n    fn padded_image(&self)', '}\n\n/// A section\'s size')
between(L + 'src/section.rt', 'fn in_image_pages(size', 'impl std::marker::Model for Widest')
edit(L + 'specs/Placement.antt',
    (1, "    -- The runtime's proof puts the two exceptions on Linux's stack.\n", ''),
    (1, '    pub last :\n        (symbol : Symbol) → is_from_linux symbol ≡ false → offset symbol ≤', '    pub last : (symbol : Symbol) → offset symbol ≤'),
    (1, 'use Bool, false\n', 'use Bool\n'),
    (1, 'use is_code, is_from_linux\n', 'use is_code\n'),
    (1, '--   LoadAddress      a page of headers', '--   LoadAddress      a page of headers, and a page of slots'),
    (1, '(base % 4096 ≡ 0)', '(base % 16384 ≡ 0)'),
    (1, '(offset (Marker LocalsStart) % 4096 ≡ 0)', '(offset (Marker LocalsStart) % 16384 ≡ 0)'),
    (1, '(offset (Marker LocalsEnd) % 4096 ≡ 0)', '(offset (Marker LocalsEnd) % 16384 ≡ 0)'),
    (1, '(4096 ≤ offset (Marker PointersStart))', '(32768 ≤ offset (Marker PointersStart))'),
    (1, '    -- Linux never maps the first or the last page of user space.\n    pub is_above_null : 4096 ≤ base', '    -- macOS maps nothing below 4 GiB, and not the last 32 MiB of user space.\n    pub is_above_null : 2 ^ 32 ≤ base'),
    (1, '    pub first : ', '''    -- The linker counts from pages of 4096 bytes. Each thread's room starts at a page of the Mac's, so an alignment
    -- below that makes no difference.
    pub is_power :
        let align = offset (Marker LocalsAlign) in (16384 % align ≡ 0) ⊎ (align % 16384 ≡ 0)
    pub first : '''),
    (1, 'offset (Marker LocalsEnd) + 4096 ≤ 2 ^ 47', 'offset (Marker LocalsEnd) + 16384 ≤ 2 ^ 47'))

# ---- What is in memory

edit(L + 'specs/Memory.antt',
    (1, '-- What is in memory once Linux has loaded the executable, before its first instruction.', '-- What is in memory once macOS has loaded the executable, before its first instruction.'),
    (1, 'from X86User.Linux.Execve.Loaded use EntryRegs, ProcessImage\n', ''),
    (1, 'from Prim.Native.Nat use', 'from MacOS.Function use Function\nfrom Prim.Native.Nat use'),
    (1, 'from Rattle.link.specs.Link use', 'from Rattle.link.specs.Image use Image\nfrom Rattle.link.specs.Internal.Maps use HasSlots, StartsWith\nfrom Rattle.link.specs.Link use image_size,'),
    (1, 'record HasItem (process : ProcessImage)', 'record HasItem (process : Image)'),
    (1, 'record HasProgram (objects : List Object) (process : ProcessImage) : Type 0 where', '-- `functions` are those that the runtime lists.\npub record HasProgram (objects : List Object) (functions : List Function) (process : Image)\n    : Type 0 where'),
    (1, '/ 4096 + 1) * 4096', '/ 16384 + 1) * 16384'),
    (1, '  pub is_small : offset (Marker LocalsEnd) ≤ MAX_IMAGE_BYTES\n', '  pub is_small : offset (Marker LocalsEnd) ≤ MAX_IMAGE_BYTES\n  -- An `adrp` gets from any place in the image to any other.\n  pub is_close : offset (Marker LocalsEnd) + 16384 ≤ 2 ^ 32\n  pub fits : offset (Marker LocalsEnd) ≤ image_size objects\n'),
    (1, '  pub starts : EntryRegs (base + offset (Runtime Start)) process.regs\n', '''  pub has_slots : HasSlots process base functions
  -- What threads run and what they read is the same.
  pub is_code : process.environment.code ≡ process.byte
  pub starts : process.pc ≡ base + offset (Runtime Start)

-- macOS starts the file, and each process that it may make of it has the program.
abbrev pub IsProgram : List Object → Bytes → Type 0
IsProgram objects = StartsWith (HasProgram objects) (definitions_of objects)
'''))
with open(os.path.join(link, 'specs/Memory.antt')) as f: text = f.read()
with open(os.path.join(link, 'specs/Memory.antt'), 'w') as f: f.write(text.replace('pub -- `functions`', '-- `functions`'))

cut(L + 'specs/Internal/Elf.antt', '-- The process has the body, and zeros after it.')
edit(L + 'specs/Internal/Elf.antt',
    (1, 'from X86User.Linux.Execve.Loaded use EntryRegs, ProcessImage\n', ''),
    (1, 'use in_pages, locals_end, size_in, start_of\n', 'use in_pages, locals_end, start_of\n'),
    (1, 'use HasBytes, Rights, executable, read_only, writable\n', 'use Rights, executable, read_only, writable\n'),
    (1, 'from RattleLemmas.Lists use flat_map, get_or_zero\n', 'from RattleLemmas.Lists use flat_map\n'),
    (1, 'pub size : 4096 + length body', 'pub size : 32768 + length body'))

# ---- The code: no file for Linux, no stubs, and no image for another runtime of macOS

edit(L + 'src/elf.rt',
    (1, 'ghost { from Rattle.link.specs.Loading use FitsIn, IsStaticPie, WhenLoaded };\n', ''),
    (1, 'ghost { from Rattle.link.specs.Internal.Sections use padded_total };\n', ''),
    (1, 'ghost { from Rattle.link.specs.TheConstants use section-PAGE_BYTES as PAGE_BYTES };\n', ''),
    (1, 'length result ≤ size + PAGE_BYTES', 'length result ≤ size + 16384'),
    (1, """    requires { spec.CanWrite sizes.now entry body }
    ensures format { IsStaticPie result }
    ensures size { FitsIn (padded_total sizes.now) result }
    ensures loads { WhenLoaded result (spec.MapsBody sizes.now entry body) }
""", '    requires { ⊥ }\n'))
between(L + 'proofs/Answers/Elf.antt', 'pub elf-write-returns-clause-format', 'pub elf-write_header-returns :')
edit(L + 'proofs/Answers/Elf.antt',
    (1, 'from Rattle.link.specs.Lemmas.Mapping use headers_are_static_pie, headers_fit, headers_map_body\n', ''))
edit(L + 'src/lib.rt',
    (1, 'ghost { from Rattle.link.specs.Link use CanLink, definitions_of, image_size };\n', 'ghost { from Rattle.link.specs.Link use CanLink, definitions_of };\n'),
    (1, 'ghost { from Rattle.link.specs.Loading use FitsIn, IsStaticPie, WhenLoaded };\n', ''),
    (1, 'ghost { from Rattle.link.specs.Memory use HasProgram };\nghost { from Rattle.link.specs.Stubs use as_linked };\n', 'ghost { from Rattle.link.specs.Memory use IsProgram };\n'),
    (1, 'mod image;\n', ''),
    (1, """    ensures succeeds { IsOk result ↔ CanLink (as_linked objects.now) }
    ensures format { IfOk result IsStaticPie }
    ensures size { IfOk result (FitsIn (image_size (as_linked objects.now))) }
    ensures loads { IfOk result (λ file. WhenLoaded file (HasProgram (as_linked objects.now))) }
""", """    ensures succeeds { IsOk result → CanLink objects.now }
    ensures loads { IfOk result (IsProgram objects.now) }
"""),
    (1, """    ensures succeeds { IsOk result ↔ CanLink objects.now }
    ensures format { IfOk result IsStaticPie }
    ensures size { IfOk result (FitsIn (image_size objects.now)) }
    ensures loads { IfOk result (λ file. WhenLoaded file (HasProgram objects.now)) }
""", """    ensures succeeds { IsOk result → CanLink objects.now }
    ensures loads { IfOk result (IsProgram objects.now) }
"""),
    (1, """    if reach::is_small(&layout) {
        return write(objects, &layout, pool);
    }
    // The stubs are x86-64 code. A64 code needs none in an image under 4 GiB, which `adrp` reaches
    // either way.
    if aarch64::is_chosen() {
        if layout.sizes().padded_total() > A64_REACH {
            return Err(Error::TooLargeForMac);
        }
        return write(objects, &layout, pool);
    }

    let larger = stubs::added(objects, pool);
    write(&larger, &Layout::new_in(&larger, pool)?, pool)
""", """    if layout.sizes().padded_total() > A64_REACH {
        return Err(Error::TooLargeForMac);
    }
    write(objects, &layout, pool)
"""),
    (1, """    if aarch64::is_chosen() {
        return mac::write_for_mac(objects, layout, body, pool);
    }
    let symbols = elf::SymbolTable::new(layout, pool)?;
    let entry = layout.address(Symbol::Runtime(Runtime::Start));
    Ok(elf::write(layout.sizes(), entry, body, symbols, pool))
""", '    mac::write_for_mac(objects, layout, body, pool)\n'))
os.remove(os.path.join(link, 'src/image.rt'))
cut(L + 'src/mac.rt', "/// The other runtime for macOS defines the static of the program's inputs")
edit(L + 'src/mac.rt',
    (1, 'use crate::{Error, Rope, contents, image};\n', 'use crate::{Error, Rope, contents};\n'),
    (1, 'return write_image(layout, body);', 'return Err(Error::NoStart);'),
    (1, 'ghost { from Rattle.link.specs.Link use definitions_of };\n', """ghost { from Rattle.link.specs.Internal.Layout use HasAddress, IsLayoutOf, address_in };
ghost { from Rattle.link.specs.Internal.Maps use MapsBody, StartsWith };
ghost { from Rattle.link.specs.Link use definitions_of };
ghost { from Rattle.object.types use Runtime, Start };
"""),
    (1, 'ghost { from RattleLemmas.Options use IfSome };\n', 'ghost { from RattleLemmas.Options use IfSome };\nghost { from RattleLemmas.Results use IfOk };\n'),
    (1, '    requires { ⊥ }\n', """    requires { HasAddress layout.now (Runtime Start) }
    ensures {
        IfOk result (
          StartsWith
            (MapsBody layout.now.sizes (address_in layout.now (Runtime Start)) body)
            (definitions_of objects.now))
    }
"""))

# ---- The lemmas

edit(L + 'specs/Link.antt',
    (1, '    pub names_fit : sum_by name_size (definitions_of objects) < MAX_NAME_BYTES\n', ''),
    (1, 'use MAX_IMAGE_BYTES, MAX_NAME_BYTES, MAX_OFFSET', 'use MAX_IMAGE_BYTES, MAX_OFFSET'))
edit(L + 'lemmas/Sections.antt', (1, '→ 4096 ≤ start_of sizes section', '→ 32768 ≤ start_of sizes section'))
edit(L + 'lemmas/Addresses.antt', (1, 'start_of sizes section % 4096 ≡ 0', 'start_of sizes section % 16384 ≡ 0'))
with open(os.path.join(link, 'proofs/Answers/Mac.antt'), 'a') as f: f.write('''
pub mac-write_for_mac-returns : goal.mac-write_for_mac-returns-goal
mac-write_for_mac-returns known =
    let sizes = known.args.layout.now.sizes in
    let names = rw known.in-Some.is at known.bound_names-names.ensures.value in
    let written =
      rw (known.start.ensures.value, known.start-2.ensures.value, known.start-3.ensures.value,
          known.locals_end.ensures.value, known.address.ensures.value, known.align-align.ensures.value,
          known.deref.ensures.value, known.sizes-sizes.ensures.value)
        at known.write.ensures.value in
    starts-if-written sizes (address_in known.args.layout.now (Runtime Start))
      (λ value is. grind_qf only (is, known.ok_or.ensures.value))
      (rw (known.as_slice.ensures.value, known.batches-batches.ensures.value) at names) written
''')
edit(L + 'proofs/Answers/Mac.antt', (1, 'from native.List use drop, take\n', 'from Rattle.link.specs.Lemmas.Mac.Starts use starts-if-written\nfrom Rattle.object.types use Runtime, Start\nfrom native.List use drop, take\n'),
    (1, 'from Rattle.link.specs.Internal.Bound use HasNames, names_from\n', 'from Rattle.link.specs.Internal.Bound use HasNames, names_from\nfrom Rattle.link.specs.Internal.Layout use address_in\n'))
edit(L + 'lemmas/Program.antt',
    (12, '4096', '32768'),
    (1, 'aligned-add, aligned_for_less, is_pages\n', 'aligned-add, aligned_for_less, divides_more, is_pages\n'),
    (1, '            omega, first_local-near layout.sizes);\n', '''            omega, first_local-near layout.sizes);
      is_power =
          let align = layout.sizes.widest.align in
          let is_alignment = layout.sizes.widest.fits.0 in
          let either : (align ≤ 16384) ⊎ (16384 ≤ align) = omega only in
          elim either [
            | inl small ↦ inl (divides_more align 16384 is_alignment (omega, refl) small)
            | inr large ↦ inr (divides_more 16384 align (omega, refl) is_alignment large)
          ];
'''),
    (1, 'use CanWrite, MapsBody, body_of, padded\n', 'use CanWrite, body_of, padded\n'),
    (1, 'from Rattle.link.specs.Internal.References use', 'from Rattle.link.specs.Internal.Maps use MapsBody\nfrom Rattle.link.specs.Internal.References use'),
    (1, 'from X86User.Linux.Execve.Loaded use ProcessImage\n', ''),
    (1, 'from Prim.Native.Nat use', 'from MacOS.Function use Function\nfrom Prim.Native.Nat use'),
    (1, 'from Rattle.link.specs.Internal.Bytes use HasAt\n', 'from Rattle.link.specs.Image use Image\nfrom Rattle.link.specs.Internal.Bytes use HasAt\n'),
    (1, 'use MAX_NAME_BYTES, MAX_OFFSET\n', 'use MAX_OFFSET\n'),
    (1, '      → sum_by name_size (definitions_of objects) < MAX_NAME_BYTES\n', ''),
    (1, 'can_link has_start references reaches names_fit = record {\n    names_fit = names_fit;\n', 'can_link has_start references reaches = record {\n'),
    (1, 'is_from_runtime, locals_footprint, name_size, slot_size\n', 'is_from_runtime, locals_footprint, slot_size\n'),
    (1, 'pub has_program : {process : ProcessImage}\n', 'pub has_program : {functions : List Function} {process : Image}\n'),
    (1, """          (body_of layout.sizes pointers rodata text variables)
          process
      → HasProgram objects process
""", """          (body_of layout.sizes pointers rodata text variables)
          functions process
      → HasProgram objects functions process
"""),
    (1, 'last = λ symbol _. address_in-last', 'last = λ symbol. address_in-last'),
    (1, '    is_small = omega only layout.sizes.fits;\n', '    is_small = omega only layout.sizes.fits;\n    is_close = maps.is_close;\n    fits = omega only is_layout.sizes_of.in_total;\n'),
    (1, '    starts = maps.starts;\n', '    has_slots = maps.has_slots;\n    is_code = maps.is_code;\n    starts = maps.starts;\n'))
