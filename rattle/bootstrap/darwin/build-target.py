#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# build-target.py [OPTION..] LABEL OUTPUT: makes a macOS program of a `rattle_binary` or `program_test` of this
# repository, such as //examples/ray_tracer/demo, with no proofs. No theorem covers it.
#
#   --level LEVEL   baseline, dev (the default, as for `rattle build`) or o3
#   --define N=V    chooses in the `select`s of the build files, as --define does for Bazel: variant=lean-zip
#   --library DIR   the library's files, by default build/stage2
#
# It takes RATTLE, the compiler (build/rattle by default), from the environment. Put the GNU tools first on PATH.
# `rattle build` compiles all crates but the library's in one process. The library is the one that the bootstrap built.

import builtins, os, pathlib, re, subprocess, sys, tempfile, time

here = os.path.dirname(os.path.realpath(__file__))
tree = os.path.realpath(os.path.join(here, '..', '..'))
rattle = os.path.realpath(os.environ.get('RATTLE') or os.path.join(tree, 'build/rattle'))
level, library, defines, words = 'dev', os.path.join(tree, 'build/stage2'), {}, sys.argv[1:]
named = []
while words:
    word = words.pop(0)
    if word == '--level' and words and words[0] in ('baseline', 'dev', 'o3'):
        level = words.pop(0)
    elif word == '--library' and words:
        library = os.path.realpath(words.pop(0))
    elif word == '--define' and words:
        name, _, value = words.pop(0).partition('=')
        defines[name] = value
    elif word.startswith('-'):
        named = []
        break
    else:
        named.append(word)
if len(named) != 2:
    sys.exit('usage: build-target.py [--level baseline|dev|o3] [--define NAME=VALUE] [--library DIR] LABEL OUTPUT')
label, output = named[0], os.path.realpath(named[1])
os.chdir(tree)

LIBRARY = ('core', 'os', 'access', 'heap', 'global', 'alloc', 'std')
packages, matched = {}, set()

# The rules of a build file, which is read as Python. A `select` takes the branch of a setting whose name is that of a
# value in `defines`, as lean_zip is of variant=lean-zip, and otherwise the default.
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
                matched.add(name.rpartition(':')[2])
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

# Each crate once, after those that it uses: its name, its root file and the names of those.
crates = {}
def add(label, package=''):
    at, name, rule = rule_at(label, package)
    if at.startswith('library/') and name in LIBRARY:
        return name
    short = name.partition('.')[0]
    if short in crates:
        if crates[short][0] != (at, name):
            sys.exit('error: two crates are named %s' % short)
        return short
    if rule.get('cc_deps') is not None or rule.get('rust_deps') is not None:
        sys.exit('error: //%s:%s calls foreign code, which this script does not link' % (at, name))
    below = [add(it, at) for it in (['//library/core'] if rule.get('uses_core', True) else []) + (rule.get('deps') or [])]
    stem = 'src/lib' if rule['kind'] in ('rattle_library', 'printed_crate') else 'src/main'
    # The sources that a bootstrap wrote come first: those of printed crates, and of crates with files in overlay/.
    roots = [os.path.join(top, it) for top in (os.path.join('build', at), at)
             for it in ([rule['root']] if rule.get('root') else [stem + '.rs', stem + '.rt'])]
    root = next((it for it in roots if os.path.exists(it)), None)
    if not root:
        sys.exit('error: //%s:%s has no %s' % (at, name, roots[-1]))
    crates[short] = ((at, name), root, below, rule)
    return short

program = add(label)
for name, value in defines.items():
    # A build file's default has no setting of its own, so a name that no `select` has is only a warning.
    if value.replace('-', '_') not in matched:
        print('note: no build file has a setting named after %s=%s, so it takes the defaults' % (name, value), file=sys.stderr)
with tempfile.TemporaryDirectory() as work:
    # `rattle build` finds a built crate's other files beside its .rti.
    for crate in LIBRARY:
        for extension, name in [('rti', 'interface'), ('rtc', 'codegen-interface'), ('rto', 'object'), ('rtg', 'export'),
                                ('rts', 'specialized'), ('rtb', 'bodies')]:
            path = os.path.join(library, crate + '.' + name)
            if os.path.exists(path):
                os.symlink(path, os.path.join(work, crate + '.' + extension))
    words = [rattle, 'build', '--unproved', '--target', 'aarch64-darwin', '--library-crates', ','.join(LIBRARY),
             '--crate-name', program, '--output', os.path.join(work, 'image')]
    words += {'baseline': ['--baseline'], 'dev': [], 'o3': ['-O3']}[level]
    if level == 'o3':
        rule = crates[program][3]
        words += ['--whole-program'] if rule.get('whole_program') else []
        words += ['--no-fallback'] if rule.get('fallback') is False else []
    for short, (_, _, _, rule) in crates.items():
        words += [it for feature in rule.get('crate_features', []) for it in ('--feature', '%s/%s' % (short, feature))]
        words += ['--no-debug-assertions', short] if rule.get('debug_assertions') is False else []
        words += ['--edition', '%s/%s' % (short, rule['crate_edition'])] if rule.get('crate_edition') else []
    words += ['%s=%s' % (crate, ','.join([os.path.join(work, crate + '.rti')] + below)) for crate, below in
              zip(LIBRARY, [[], ['core'], ['core'], ['core', 'os', 'access'], ['core', 'os', 'access', 'heap'],
                            ['core', 'access', 'heap', 'global'], ['core', 'os', 'access', 'heap', 'global', 'alloc']])]
    words += ['%s=%s' % (short, ','.join([root] + below)) for short, (_, root, below, _) in crates.items()]
    begun = time.time()
    if subprocess.run(words).returncode:
        sys.exit(1)
    built = time.time()
    if subprocess.run([os.path.join(here, 'link-image.sh'), os.path.join(work, 'image'), output]).returncode:
        sys.exit(1)
    print('%s: %d crates at %s, built in %.1f s and linked in %.1f s' % (label, len(crates), level, built - begun, time.time() - built), file=sys.stderr)
