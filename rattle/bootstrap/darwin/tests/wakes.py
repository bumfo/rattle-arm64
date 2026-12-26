#!/usr/bin/env python3
# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

"""wakes.py: builds wakes.rt with the compiler RATTLE, at the baseline, runs it on this Mac and checks its status. Its crate
stands in for `core`, so programs.py can't build it."""

import os, subprocess, sys, tempfile

here = os.path.dirname(os.path.realpath(__file__))
with tempfile.TemporaryDirectory() as work:
    image, program = os.path.join(work, 'image'), os.path.join(work, 'wakes')
    subprocess.run([os.environ['RATTLE'], 'build', '--unproved', '--target', 'aarch64-darwin', '--baseline', '--library-crates',
                    'core', '--crate-name', 'core', '--output', image, 'core=' + os.path.join(here, 'wakes.rt')], check=True)
    subprocess.run([os.path.join(here, '..', 'link-image.sh'), image, program], check=True)
    status = subprocess.run([program], timeout=60).returncode
print('wakes: %d of 24' % status)
sys.exit(status != 24)
