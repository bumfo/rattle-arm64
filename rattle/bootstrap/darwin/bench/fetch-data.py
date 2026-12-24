#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# fetch-data.py FOLDER: downloads the files that the show case zlib is measured on, and checks their SHA-256 sums.
#
# They are the two corpora on which upstream tuned its codec, some web files of its held-out set, all from the places
# that examples/zlib/benchmark/sources.txt pins, and one of the downloads as it is, since a .zip file doesn't compress.
# FOLDER/SHA256SUMS lists them for `shasum -a 256 -c`. No other data is sent than the requests for these files.

import hashlib, io, os, re, subprocess, sys, tarfile, zipfile

here = os.path.dirname(os.path.realpath(__file__))
upstream = os.path.realpath(os.path.join(here, '../../../examples/zlib/benchmark'))
if len(sys.argv) not in (2, 3):
    sys.exit('usage: fetch-data.py FOLDER [UPSTREAM, the folder examples/zlib/benchmark]')
folder, upstream = os.path.realpath(sys.argv[1]), os.path.realpath(sys.argv[2]) if len(sys.argv) == 3 else upstream

# For each of upstream's held-out files, the download that has it and its path there.
WEB = {
    'web-handlebars.min.js': ('handlebars', 'package/dist/handlebars.min.js'),
    'web-onnxruntime.wasm': ('onnxruntime-web', 'package/dist/ort-wasm-simd-threaded.wasm'),
    'web-plotly.js': ('plotly.js-dist', 'package/plotly.js'),
    'web-vue.js': ('vue', 'package/dist/vue.global.js'),
}
LONGEST = 32 << 20

sources = {}
for line in open(os.path.join(upstream, 'sources.txt')):
    words = line.split()
    if len(words) == 3 and not line.startswith('#'):
        sources[words[1]] = words[0], words[2]
sums = {name: known for known, name in (line.split() for line in open(os.path.join(upstream, 'corpus.sha256')))}

def download(name):
    known, url = sources[name]
    data = subprocess.run(['curl', '--fail', '--silent', '--show-error', '--location', '--retry', '3', url],
                          check=True, stdout=subprocess.PIPE).stdout
    # A sum of the unpacked files is checked file by file below.
    if not known.startswith('files:') and hashlib.sha256(data).hexdigest() != known:
        sys.exit('error: %s is not the file that upstream had' % url)
    return data

made = {}
def write(name, data):
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as out:
        out.write(data)
    made[name] = hashlib.sha256(data).hexdigest()
    if sums.get('corpus/' + name, made[name]) != made[name]:
        sys.exit('error: %s is not the file that upstream had' % name)
    print('%9d %s' % (len(data), name), flush=True)

with zipfile.ZipFile(io.BytesIO(download('canterbury'))) as packed:
    for entry in packed.namelist():
        found = re.search(r'/corpora/canterbury/([^/]+)$', entry)
        if found and 'corpus/canterbury/' + found.group(1) in sums:
            write('canterbury/' + found.group(1), packed.read(entry))
for name in sources:
    if name.startswith('silesia/'):
        data = download(name)
        with zipfile.ZipFile(io.BytesIO(data)) as packed:
            for entry in packed.namelist():
                write('silesia/' + os.path.basename(entry), packed.read(entry))
        if name == 'silesia/reymont':
            write('packed/reymont.zip', data)
for name, (source, member) in WEB.items():
    with tarfile.open(fileobj=io.BytesIO(download(source))) as packed:
        write('held-out/' + name, packed.extractfile(member).read()[:LONGEST])

with open(os.path.join(folder, 'SHA256SUMS'), 'w') as out:
    for name in sorted(made):
        out.write('%s  %s\n' % (made[name], name))
print('%d files in %s' % (len(made), folder))
