#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# prove.py [OPTION..] [TARGET..]: checks proofs of this repository's crates on this Mac, for x86-64 Linux
# or, with --target, for macOS. It uses the native compiler and no Bazel. A TARGET is a crate, a theorem_test or
# a test_suite, like //library/core or //compiler:proved. The last is the default: the theorems of all the
# compiler's crates.
#
#   --tree DIR     the `rattle` folder whose crates to prove, if not this one: upstream's, for example
#   --work DIR     where the results go, by default build/proofs
#   --target aarch64-darwin
#                  prove them for macOS. std is then the one that library/darwin/make-std.sh writes, less the proofs
#                  that library/darwin/std/unproved.txt names, and a verdict's executable is for macOS. It is made by
#                  the code that bootstrap/proof-a64 proves, or not at all
#   --threads N    how many threads each step may take, 12 by default
#   --cpus N       how many processors all the steps may take, by default the machine's
#   --list         print the crates and stop
#   --contracts    stop at each crate's contracts
#   --verdicts     get the verdict of each program too, which a TARGET may then name. Its executable is a baseline
#                  build
#   --theorems     prove the theorem of each program too, without its verdict. That is all that this script can do for one
#                  that takes the contracts of foreign code as axioms, such as //compiler/cli/rattle
#   --below        prove the crates below each TARGET too. The theorem of a crate assumes their contracts, and otherwise
#                  this names those that it didn't prove
#   --caches       keep antt's cache beside each output, for bootstrap/recheck. A verdict's step then lists those that
#                  recheck.sh takes for it in NAME.verdict.caches
#
# It takes these from the environment: RATTLE, the compiler (build/rattle by default), and ANTT, antt itself
# (build/cargo/release/antt), which computes the source of one crate. Put the GNU tools first on PATH.
#
# It reads each BUILD.bazel as Python and runs the steps of bazel/rules.bzl and bazel/proofs.bzl with the
# same options: a crate's interface, contracts, theorem and typing, and the checks of the logic. A step whose
# compiler, options and inputs haven't changed since it last passed is passed over. One that fails stops only
# what reads its output. Each step's output from the compiler is in its .log, and its time and memory in
# WORK/times.tsv.
#
# Without --verdicts or --theorems it names the tests that it leaves out.

import builtins, collections, hashlib, json, os, pathlib, re, shutil, subprocess, sys, threading, time

here = os.path.dirname(os.path.realpath(__file__))
own = os.path.realpath(os.path.join(here, '..', '..'))

def usage():
    sys.exit('usage: prove.py [--tree DIR] [--work DIR] [--target aarch64-darwin] [--threads N] [--cpus N] [--list] [--contracts | --verdicts | --theorems] [--below] [--caches] [TARGET..]')

options, targets = {'tree': own, 'work': os.path.join(own, 'build/proofs')}, []
words = sys.argv[1:]
while words:
    word = words.pop(0)
    if word in ('--tree', '--work') and words:
        options[word[2:]] = os.path.realpath(words.pop(0))
    elif word in ('--threads', '--cpus') and words:
        options[word[2:]] = int(words.pop(0))
    elif word == '--target' and words[:1] == ['aarch64-darwin']:
        options['target'] = words.pop(0)
    elif word in ('--list', '--contracts', '--verdicts', '--theorems', '--below', '--caches'):
        options[word[2:]] = True
    elif word.startswith('-'):
        usage()
    else:
        targets.append(word)
targets = targets or ['//compiler:proved']
rattle = os.path.realpath(os.environ.get('RATTLE') or os.path.join(own, 'build/rattle'))
antt = os.path.realpath(os.environ.get('ANTT') or os.path.join(own, 'build/cargo/release/antt'))
tree, work = options['tree'], options['work']
os.makedirs(work, exist_ok=True)
os.chdir(tree)
for_mac, most_threads = 'target' in options, options.get('threads', 12)
target_words = ['--target', options['target']] if for_mac else []

# ---- The build files

packages, digests = {}, {}

def rules_of(package):
    if package in packages:
        return packages[package]
    rules = packages[package] = {}
    path = os.path.join(package, 'BUILD.bazel')
    if not os.path.exists(path):
        raise SystemExit('error: there is no %s' % path)
    code = open(path).read()

    def recorder(kind):
        def record(*_, **arguments):
            if 'name' in arguments:
                rules[arguments['name']] = dict(arguments, kind=kind)
            return ''
        return record
    def files_like(patterns, exclude=(), **_):
        top = pathlib.Path(package)
        found = {str(it.relative_to(top)) for pattern in patterns for it in top.glob(pattern) if it.is_file()}
        return sorted(found - {str(it.relative_to(top)) for pattern in exclude for it in top.glob(pattern)})

    # Constants from a .bzl file matter to no crate that this script proves.
    names = {name: name for loaded in re.findall(r'^load\((.*?)\)', code, re.M | re.S) for name in re.findall(r'"([A-Z][A-Z_]*)"', loaded)}
    names.update({name: recorder(name) for name in re.findall(r'\b([A-Za-z_]\w*)\(', code) if not hasattr(builtins, name)})
    names.update({'__builtins__': builtins, 'glob': files_like, 'LIBRARY': [], 'LIMITS': []})
    exec(compile(code, path, 'exec'), names)
    return rules

# A label's package and name.
def place(label, package=''):
    at, _, name = label.partition(':')
    at = at[2:] if at.startswith('//') else package
    return at, name or os.path.basename(at)

def rule_at(label, package=''):
    at, name = place(label, package)
    if at == 'antt':
        return at, name, None
    rule = rules_of(at).get(name)
    if rule and rule['kind'] == 'alias' and rule['actual'].startswith(('/', ':')):
        return rule_at(rule['actual'], at)
    return at, name, rule

# ---- Steps

Step = collections.namedtuple('Step', 'name words inputs outputs cpus megabytes needs weight')
steps = {}

# WORDS are the command, and INPUTS and OUTPUTS paths. NEEDS has the names of the steps that write some of the inputs.
def add_step(name, words, inputs, outputs, cpus, megabytes, needs, weight=1):
    steps[name] = Step(name, words, inputs, outputs, cpus, megabytes, needs, weight)
    return name

def files_below(folder, pattern):
    return sorted(str(it) for it in pathlib.Path(folder).glob(pattern) if it.is_file())

def output_of(package, name, extension):
    folder = os.path.join(work, package)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, name + '.' + extension)

# ---- The logic

# The folder of an antt library's modules. antt's own and the model of x86-64 are beside the tree. The table of
# system calls, which is taken from that model, is a copy of the one that the bootstrap puts in build/, since a
# bootstrap that runs meanwhile writes that one again.
def folder_of(label, package):
    at, name = place(label, package)
    if at == 'antt':
        return {'std': '../antt/lib', 'native': '../antt/lib/native', 'text': '../antt/lib/native-text',
                'reals': '../antt/lib/reals', 'collections': '../antt/port/collections',
                'seplogic': '../antt/port/seplogic'}[name] + '/src'
    if at == 'logic/linux/table':
        copy = os.path.join(work, 'call-table')
        if copy not in digests:
            digests[copy] = None
            shutil.rmtree(copy, ignore_errors=True)
            shutil.copytree(os.path.join(own, 'build/call-table'), copy)
        return copy + '/src'
    if at == 'compiler/backend/refinement/model/source':
        return {'x86': '../x86-model/x86/antt/X86', 'x86-user': '../x86-model/x86-user/antt/X86User'}[name]
    return at + '/src'

Logic = collections.namedtuple('Logic', 'folders hashes checked bases step')
logics = {}

def quiet(command, **others):
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **others)
    if done.returncode:
        raise SystemExit('error: %s: %s' % (' '.join(command[:4]), done.stderr.decode(errors='replace')))
    return done.stdout

def hash_of_library(name, folder):
    files = [os.path.relpath(file, folder) for file in files_below(folder, '**/*.antt')]
    if not files:
        raise SystemExit('error: the library %s has no module in %s' % (name, folder))
    return quiet(['bash', 'bazel/hash_library.sh', name, folder, *files]).decode()

# The libraries of a `logic`, and the text of its hashes.
def sources_of(label, package):
    at, name, rule = rule_at(label, package)
    folders, hashes = sources_of(rule['base'], at) if rule.get('base') else ({}, '')
    folders = dict(folders)
    for library, known in rule['libraries'].items():
        folders[known] = folder_of(library, at)
        hashes += hash_of_library(known, folders[known])
    return folders, hashes

# A checked_logic or a rattle_logic, with the step that checks it.
def logic_of(label, package=''):
    at, name, rule = rule_at(label, package)
    key = '//%s:%s' % (at, name)
    if key in logics:
        return logics[key]
    if rule['kind'] == 'checked_logic':
        base = logic_of(rule['base'], at) if rule.get('base') else None
        folders, hashes = sources_of(rule['logic'], at)
    else:
        base = logic_of(rule['base'], at) if rule.get('base') else logic_of('//bazel:checked_linux_logic')
        folders, hashes = dict(base.folders), open(base.hashes).read()
        for library, known in rule['libraries'].items():
            folders[known] = folder_of(library, at)
            hashes += hash_of_library(known, folders[known])

    listed = output_of(at, name, 'hashes')
    with open(listed, 'w') as f:
        f.write(hashes)
    checked = output_of(at, name, 'checked')
    words = [rattle, 'logic', '--crate-name', name, '--output', checked, '--threads', str(most_threads)]
    words += [word for axiom in rule.get('axioms', []) for word in ['--axiom', axiom]]
    words += ['--logic-hashes', listed] + [word for known, folder in folders.items() for word in ['--logic', '%s=%s' % (known, folder)]]
    if base:
        words = ['bash', '-c', 'set -e; cp -RL "$1"/. "$2"; chmod -R u+w "$2"; shift 2; exec "$@"', 'logic', base.checked, checked] + words
    step = add_step(key, words, [listed], [checked], 8, 5000, [base.step] if base else [], 50)
    logics[key] = Logic(folders, listed, checked, base, step)
    return logics[key]

# ---- Sources that Bazel generates, which need the logic but no proof

# The hash that steps.sh and Bazel give the compiler's source on x86-64 Linux, so the proofs are the same as there. It is of
# all the compiler's crates but the one that has the hash, and a generated file counts by its place.
def hash_compiler():
    found, waiting, lines = set(), ['compiler/cli/rattle'], []
    while waiting:
        label = waiting.pop()
        if label in found or label.startswith('compiler/cli/source-hash'):
            continue
        found.add(label)
        at, name = place('//' + label)
        waiting += ['library/core', *re.findall(r'^ *(?:deps = \[)?"//([^"]*)"', open(at + '/BUILD.bazel').read(), re.M)]
        written = [(file, file) for file in files_below(at, 'src/**/*.rt')] or [(generated(at, name), at + '/src/lib.rt')]
        lines += ['%s  %s\n' % (digest_of(file), shown) for file, shown in written]
    return hashlib.sha256(''.join(sorted(set(lines), key=str.encode)).encode()).hexdigest()[:16]

def generated(package, name):
    path = output_of(package, name, 'rt')
    if package == 'compiler/proving/logic-hashes':
        text = quiet(['bash', package + '/quote.sh'], input=sources_of('//bazel:stated_logic', '')[1].encode())
    elif package == 'compiler/cli/source-hash':
        text = quiet(['bash', package + '/quote.sh'], input=hash_compiler().encode())
    elif package == 'compiler/backend/abi/tables/listings':
        listing = quiet([antt, 'nf', '--whole', '--no-cache', 'compiler/backend/abi/tables/assembly/src/Print.antt', 'text'])
        text = open(package + '/line.rt', 'rb').read() + listing.replace(b'"', b'')
    else:
        raise SystemExit('error: this script cannot generate the source of //%s:%s' % (package, name))
    if not os.path.exists(path) or open(path, 'rb').read() != text:
        with open(path, 'wb') as f:
            f.write(text)
    return path

# ---- The crates

# LINKED is what a verdict reads of the crate, and LINKS the step that writes it.
Crate = collections.namedtuple('Crate', 'label name is_library interface codegen_interface contracts below library compiled stated proof linked links logic')
crates = {}

# How much memory each step reserves, and how many processors: the figures of bazel/proofs.bzl.
def megabytes_for(step, rule, is_library):
    large = rule.get('large', False)
    if is_library:
        figures = {'contracts': 3100, 'theorem': 7900, 'typing': 2500} if large else {'contracts': 1200, 'theorem': 2000, 'typing': 800}
        return figures[step] * 135 // 100
    figures = {'contracts': 7500, 'theorem': 12500, 'typing': 3500} if large else {'contracts': 1900, 'theorem': 4400, 'typing': 1100}
    least = {'contracts': 2400, 'theorem': 3600, 'typing': 2000}[step] if place(rule.get('logic', ''))[0] == 'compiler' else 0
    return max(figures[step] * 80 // 100, least, rule.get('proof_megabytes', 0))

PROGRAMS = ('rattle_binary', 'program_test')

def size_of(files):
    return sum(os.path.getsize(file) for file in files) // 10000 + 1

def crate_of(label, package=''):
    at, name, rule = rule_at(label, package)
    kept = False
    if not rule and name.endswith('.tests'):
        rule, kept = rules_of(at).get(name[:-len('.tests')]), True
    printed = rule and rule['kind'] == 'printed_crate'
    is_program = bool(rule) and rule['kind'] in PROGRAMS and bool(options.get('verdicts') or options.get('theorems'))
    if printed:
        rule = dict(rule, const_eval=True)
    elif not rule or rule['kind'] != 'rattle_library' and not is_program:
        raise SystemExit('error: //%s:%s is no crate that this script can prove' % (at, name))
    key = '//%s:%s' % (at, name)
    if key in crates:
        return crates[key]
    if rule.get('proved') is False:
        raise SystemExit('error: %s has no proofs' % key)

    short = name.partition('.')[0]
    # The Mac's std has the same rule, and other sources and proofs.
    label_at = at
    if for_mac and key == '//library/std:std':
        at = 'build/library/darwin/std'
        listed = open('library/darwin/std/unproved.txt').read().splitlines()
        rule = dict(rule, unproved=rule['unproved'] + [line for line in listed if line and line[0] != '#'])
    deps = (['//library/core'] if rule.get('uses_core', True) else []) + rule.get('deps', []) + (rule.get('test_deps', []) if kept else [])
    deps = [crate_of(dep, label_at) for dep in deps]
    is_library = label_at == 'library/' + short

    if printed or rules_of(label_at).get(rule.get('root')):
        root = generated(at, name)
        sources = [root]
    else:
        stem = 'src/main' if is_program else 'src/lib'
        roots = [rule['root']] if rule.get('root') else [stem + '.rs', stem + '.rt']
        root = [os.path.join(at, file) for file in roots if os.path.exists(os.path.join(at, file))][0]
        sources = files_below(at, 'src/**/*')
    specs = files_below(at, 'specs/**/*.antt') + files_below(at, 'lemmas/**/*.antt')
    proofs = files_below(at, 'proofs/**/*.antt')
    impls = [file for file in proofs if file == at + '/proofs/Impls.antt' or file.startswith(at + '/proofs/Impls/')]

    # The words that name the crate, and its conditions.
    def named(library):
        found = ['--crate-name', short] + (['--library-crates', ','.join(library)] if library else [])
        for feature in rule.get('crate_features', []):
            found += ['--feature', '%s/%s' % (short, feature)]
        if rule.get('debug_assertions') is False:
            found += ['--no-debug-assertions', short]
        if rule.get('crate_edition'):
            found += ['--edition', '%s/%s' % (short, rule['crate_edition'])]
        for variable, value in rule.get('crate_env', {}).items():
            found += ['--env', '%s/%s=%s' % (short, variable, value)]
        return found + (['--tests'] if kept else [])
    itself = [short] if is_library else []

    def each(option, values):
        return [word for value in values for word in [option, value]]

    interface, layouts = output_of(label_at, name, 'rti'), output_of(label_at, name, 'rtc')
    interfaces, codegen_interfaces = [dep.interface for dep in deps], [dep.codegen_interface for dep in deps]
    threads = str(rule.get('threads', 1))
    compiled = add_step(key + ' interface',
        [rattle, 'interface', *target_words, *named(itself), '--threads', threads, '--output', interface, *each('--interface', interfaces),
         *each('--codegen-interface', codegen_interfaces), '--codegen-output', layouts, root],
        sources + interfaces + codegen_interfaces, [interface, layouts], 1, 1000, [dep.compiled for dep in deps])

    logic = logic_of(rule.get('logic', '//bazel:checked_logic'), at)
    library = {it: crate for dep in deps for it, crate in dep.library.items()}
    direct = list({crate.contracts: crate for crate in [*library.values(), *deps]}.values())
    below = list({crate.contracts: crate for dep in deps for crate in dep.below}.values())
    # Only a verdict takes a name with no dot, which is a crate's with foreign functions.
    axioms = [it for it in rule.get('axioms', []) if '.' in it]
    for_constants = codegen_interfaces if rule.get('const_eval') else []
    contracts = output_of(label_at, name, 'contracts')
    beside = [contracts + '.below', contracts + '.layouts', contracts + '.records']

    def antt_name(folder, file):
        inside = os.path.relpath(file, at)
        if folder == 'specs' and inside.startswith('proofs/'):
            return '../' + inside
        return 'Lemmas/' + inside[len('lemmas/'):] if inside.startswith('lemmas/') else inside[len(folder) + 1:]
    def antt_files(option, folder, files):
        return each(option, ['%s=%s' % (antt_name(folder, file), file) for file in files])

    # Contracts and theorems both hold from the crate's own depth up.
    def proving(step, output, more, others, needs, weight, outputs=(), libraries=()):
        depth = rule.get('needs_type_depth', -1)
        words = [rattle, step, *target_words, *named(list(libraries) + itself), '--output', output, '--threads', str(max(int(threads), 12) if most_threads == 12 else most_threads),
                 *each('--axiom', axioms), '--logic-hashes', logic.hashes,
                 *each('--logic', ['%s=%s' % it for it in logic.folders.items()]), '--checked-logic', logic.checked,
                 *(['--max-type-depth', str(depth)] if depth >= 0 and step != 'typing' else []), *more]
        return add_step('%s %s' % (key, step), words, [logic.hashes, *others], [output, *outputs], {'theorem': 5, 'verdict': 5}.get(step, 2),
                        megabytes_for(step, rule, is_library), [logic.step, *needs], weight)

    def source_words(read):
        return [*each('--interface', interfaces), *each('--codegen-interface', for_constants), *each('--contracts', read)]
    given = [crate.contracts for crate in direct]
    source_inputs = sources + interfaces + for_constants + given + [path + '.below' for path in given]
    source_needs = [dep.compiled for dep in deps] + [crate.stated for crate in direct]

    stated = proving('contracts', contracts, source_words(given) + antt_files('--antt', 'specs', specs + impls) + ['--untracked', root],
                     source_inputs + specs + impls, source_needs, size_of(sources + specs), beside, list(library))

    selection = each('--processor', [rule['processor']] if rule.get('processor') else [])
    selection += each('--unproved-module', rule.get('unproved', []) + (rule.get('unproved_tests', []) if kept else []))
    selection += antt_files('--antt', 'proofs', proofs)
    theorem = output_of(label_at, name, 'theorem')
    weight = size_of(sources + specs + proofs) * 3
    if kept or is_program:
        proof = proving('theorem', theorem, source_words(given) + selection + antt_files('--spec', 'specs', specs + impls) + ['--untracked', root],
                        source_inputs + specs + proofs, source_needs, weight)
        linked, links = theorem, proof
    else:
        sliced = ['--sliced'] if rule.get('sliced') else []
        untyped = proving('theorem', theorem, source_words(given + [contracts]) + selection + sliced + ['--untracked', root],
                          source_inputs + [contracts, contracts + '.below', contracts + '.records'] + proofs, [*source_needs, stated], weight)
        proof = proving('typing', output_of(label_at, name, 'typing'), each('--contracts', [crate.contracts for crate in below]) + [theorem] + sliced,
                        [theorem] + [path for crate in below for path in [crate.contracts, crate.contracts + '.layouts']],
                        [untyped, *[crate.stated for crate in below]], size_of(sources))
        # A verdict checks the types of what it takes of a sliced crate.
        linked, links = (theorem, untyped) if sliced else (output_of(label_at, name, 'typing'), proof)

    if is_program and options.get('verdicts'):
        proof = verdict_of(at, name, rule, short, below, theorem, links)
    crate = Crate(key, short, is_library, interface, layouts, contracts, [], library, compiled, stated, proof, linked, links, logic)
    crate.below.extend([*below, crate])
    if is_library:
        crate = crate._replace(library=dict(library, **{short: crate}))
    crates[key] = crate
    return crate

# The step that checks the whole program and compiles what was proved. BELOW are its crates, each after those that it uses.
def verdict_of(at, name, rule, short, below, theorem, links):
    own, linux = logic_of(rule.get('logic', '//bazel:checked_logic'), at), logic_of('//bazel:checked_darwin_logic' if for_mac else '//bazel:checked_linux_logic')
    base = own
    while base and base.hashes != linux.hashes:
        base = base.bases
    logic = own if base else linux
    output = output_of(at, name, 'verdict')
    linked = [crate.linked for crate in below] + [theorem]
    words = [rattle, 'verdict', *target_words, '--crate-name', short, '--output', output, '--threads', str(max(rule.get('threads', 1), 12) if most_threads == 12 else most_threads),
             *[word for axiom in rule.get('axioms', []) for word in ['--axiom', axiom]], '--logic-hashes', logic.hashes,
             *[word for it in logic.folders.items() for word in ['--logic', '%s=%s' % it]], '--checked-logic', logic.checked, '--baseline',
             *(['--processor', rule['processor']] if rule.get('processor') else []), *linked]
    step = add_step('//%s:%s verdict' % (at, name), words, [logic.hashes, *linked], [output], 5,
                    max(8000 if place(rule.get('logic', ''))[0] == 'compiler' else 4000, rule.get('proof_megabytes', 0)),
                    [logic.step, links, *[crate.links for crate in below]], 100)

    # The checked logics that the crates use, each after its base, and then the crates' caches, as recheck/caches.sh has them.
    checked = []
    def add(it):
        if it and it.checked not in checked:
            add(it.bases)
            checked.append(it.checked)
    for crate in below:
        add(crate.logic)
    add(own)
    add(linux)
    caches = [path + '.cache' for crate in below for path in dict.fromkeys([crate.contracts, os.path.splitext(crate.linked)[0] + '.theorem', crate.linked])]
    with open(output + '.caches', 'w') as f:
        f.write(''.join(path + '\n' for path in [*checked, *caches, theorem + '.cache', output + '.cache']))
    # bootstrap/darwin/tests/platforms.py runs these again with changes.
    with open(output + '.words', 'w') as f:
        f.write(''.join(word + '\n' for word in words))
    return step

# The crates whose theorems TARGET checks.
left_out = []

def proved_by(label, package=''):
    at, name, rule = rule_at(label, package)
    kind = rule['kind'] if rule else None
    if kind == 'test_suite':
        return [crate for test in rule['tests'] for crate in proved_by(test, at)]
    if kind == 'theorem_test':
        return proved_by(rule['crate'], at)
    if kind == 'verdict_test' and (options.get('verdicts') or options.get('theorems')):
        return proved_by(rule['program'], at)
    if kind in PROGRAMS and (options.get('verdicts') or options.get('theorems')):
        return [crate_of(label, package)]
    if kind in ('verdict_test', 'sh_test', *PROGRAMS):
        left_out.append('//%s:%s' % (at, name))
        return []
    return [crate_of(label, package)]

# ---- Running the steps

# The hash of a file, or of a checked logic's own, which stands for its folder.
def digest_of(path):
    state = os.stat(path)
    known = (state.st_mtime_ns, state.st_size, state.st_ino)
    if digests.get(path, [None])[0] != known:
        found = hashlib.sha256()
        with open(path, 'rb') as f:
            for part in iter(lambda: f.read(1 << 22), b''):
                found.update(part)
        digests[path] = known, found.hexdigest()
    return digests[path][1]

# The places of TREE and WORK are left out, so a copy of both keeps its results.
names = {work: '<work>', tree: '<tree>'}
places = re.compile('(?:%s)(?=/|$)' % '|'.join(re.escape(it) for it in sorted(names, key=len, reverse=True)))
def key_of(step, keys):
    # How many threads a step has doesn't change its result.
    own = [word for word, before in zip(step.words[1:], step.words) if '--threads' not in (word, before)]
    text = [digest_of(rattle), *own, *['%s %s' % (path, digest_of(path)) for path in step.inputs]]
    text = [re.sub(places, lambda it: names[it.group()], word) for word in text]
    # A checked logic is a folder that only its own step writes.
    text += [keys[need] for need in step.needs if need in keys and ' ' not in need]
    return hashlib.sha256('\0'.join(text).encode()).hexdigest()

def remove(path):
    shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.path.lexists(path) and os.remove(path)

def run(step, keys):
    key, at = key_of(step, keys), step.outputs[0]
    keys[step.name] = key
    # A checked logic is a cache itself, and a crate's interface has none.
    keeps = options.get('caches') and ' ' in step.name and not step.name.endswith(' interface')
    try:
        if open(at + '.key').read() == key and all(os.path.exists(path) for path in step.outputs + ([at + '.cache'] if keeps else [])):
            return 'kept', 0, 0, 0
    except FileNotFoundError:
        pass
    for path in [at + '.key', at + '.cache', *step.outputs]:
        remove(path)
    if ' ' not in step.name:
        os.makedirs(at)
    start = time.time()
    with open(at + '.log', 'wb') as log:
        process = subprocess.Popen(step.words, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        _, status, used = os.wait4(process.pid, 0)
        process.returncode = status
    took = time.time() - start
    # Only a recheck reads antt's cache beside an output.
    if not keeps:
        remove(at + '.cache')
    passed = status == 0 and all(os.path.exists(path) for path in step.outputs)
    # The key is of what the step was to read. Somebody may have changed a file since, before the step read it or after.
    if passed and key_of(step, keys) != key:
        passed = False
        for path in step.outputs:
            remove(path)
        with open(at + '.log', 'a') as log:
            log.write('\nerror: a file that this step reads changed while it ran\n')
    if passed:
        with open(at + '.key', 'w') as f:
            f.write(key)
    # macOS counts bytes, and Linux KiB.
    megabytes = used.ru_maxrss / (2**20 if sys.platform == 'darwin' else 2**10)
    return 'passed' if passed else 'FAILED', took, used.ru_utime + used.ru_stime, megabytes

def run_all(wanted):
    needed, order = set(), []
    def visit(name):
        if name in needed:
            return
        needed.add(name)
        for need in steps[name].needs:
            visit(need)
        order.append(name)
    for name in wanted:
        visit(name)

    # First comes what the longest chain of steps waits for.
    readers, height = collections.defaultdict(list), {}
    for name in order:
        for need in set(steps[name].needs):
            readers[need].append(name)
    for name in reversed(order):
        height[name] = steps[name].weight + max([height[it] for it in readers[name]], default=0)

    free = {'cpus': max(options.get('cpus', os.cpu_count()), 8), 'megabytes': os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') // 2**20 * 3 // 4}
    waiting, state, keys, changed = sorted(order, key=lambda it: -height[it]), {}, {}, threading.Condition()
    times = open(os.path.join(work, 'times.tsv'), 'a')
    begin = time.time()

    def work_on(step):
        try:
            result = run(step, keys)
        except Exception as error:
            result = 'FAILED', 0, 0, 0
            print('%s: %s' % (step.name, error), flush=True)
        with changed:
            state[step.name] = result[0]
            free['cpus'] += step.cpus
            free['megabytes'] += step.megabytes
            if result[0] != 'kept':
                times.write('%s\t%s\t%.1f\t%.1f\t%.0f\n' % (step.name, *result))
                times.flush()
                print('%5d s  %4d/%d  %s  %s  %.0f s, %.1f GB' % (time.time() - begin, len(state), len(order), result[0], step.name, result[1], result[3] / 1024), flush=True)
            changed.notify()

    with changed:
        while waiting or any(it == 'runs' for it in state.values()):
            for name in list(waiting):
                step = steps[name]
                if any(state.get(need) in ('FAILED', 'blocked') for need in step.needs):
                    state[name] = 'blocked'
                    waiting.remove(name)
                    break
                ready = all(state.get(need) in ('passed', 'kept') for need in step.needs)
                if ready and step.cpus <= free['cpus'] and step.megabytes <= free['megabytes']:
                    state[name] = 'runs'
                    waiting.remove(name)
                    free['cpus'] -= step.cpus
                    free['megabytes'] -= step.megabytes
                    threading.Thread(target=work_on, args=[step]).start()
                    break
            else:
                changed.wait()
    return state, time.time() - begin

def main():
    wanted = list({crate.label: crate for target in targets for crate in proved_by(target)}.values())
    if options.get('below'):
        wanted = list({crate.label: crate for it in wanted for crate in [*it.below, it]}.values())
    if options.get('list'):
        print('\n'.join(crate.label for crate in wanted))
        return
    state, took = run_all([crate.stated if options.get('contracts') else crate.proof for crate in wanted])
    failed = sorted(name for name, it in state.items() if it == 'FAILED')
    for name in failed:
        log = open(steps[name].outputs[0] + '.log', errors='replace').read().strip().splitlines()
        print('\n%s failed:\n%s' % (name, '\n'.join('  ' + line[:300] for line in log[:12])))
    blocked = [name for name, it in state.items() if it == 'blocked']
    proved = [crate for crate in wanted if state[crate.stated if options.get('contracts') else crate.proof] in ('passed', 'kept')]
    if left_out:
        print('\nleft out: ' + ' '.join(left_out))
    # A theorem assumes the contracts of the crates below it. Only a verdict checks all of them together.
    if not options.get('contracts') and not options.get('verdicts'):
        assumed = sorted({below.label for crate in wanted for below in crate.below} - {crate.label for crate in wanted})
        if assumed:
            print('\nassumed, since this run proves only the contracts of what TARGET names: ' + ' '.join(assumed))
        unproved = ['%s (%s)' % (crate.label, ', '.join(modules)) for crate in wanted for modules in [(rule_at(crate.label)[2] or {}).get('unproved')] if modules]
        if unproved:
            print('\nmodules with contracts that have no proof: ' + ' '.join(unproved))
    print('\n%d of %d crates %s, %d steps failed, %d more wait for them, %d s' % (
        len(proved), len(wanted), 'have contracts' if options.get('contracts') else 'are proved', len(failed), len(blocked), took))
    sys.exit(bool(failed))

main()
