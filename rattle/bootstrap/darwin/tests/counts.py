# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0

# For the tests that build programs at dev or O3: how many functions the level's generator compiled and declined. A function
# that it declines goes to the baseline, so a program passes without it, and one that declines everything passes every test.

import collections, os, re

# The compiler's environment. `rattle build -O3` gives no number of functions, but it says a line for each with this.
def environment():
    return dict(os.environ, RATTLE_A64_LOG='1')

# What the compiler said with --notes at dev or O3, as the numbers of functions compiled and declined.
def of(said):
    totals = re.findall(r'^note: (\d+) of (\d+) functions are left to the baseline generator$', said, flags=re.M)
    if totals:
        declined = sum(int(it[0]) for it in totals)
        return collections.Counter(compiled=sum(int(it[1]) for it in totals) - declined, declined=declined)
    return collections.Counter(compiled=len(re.findall(r'^a64: function ', said, flags=re.M)),
                               declined=len(re.findall(r'^ *(?:note: )?`.*` is left to the baseline generator \(', said, flags=re.M)))

# What the compiler said without the lines for the functions that it compiled.
def without(said):
    return re.sub(r'(?m)^a64: .*\n?', '', said)

# Prints the numbers for all programs. It gives whether the level's generator compiled any function.
def tell(level, counts):
    print('%s compiled %d functions and declined %d' % (level, counts['compiled'], counts['declined']), flush=True)
    return counts['compiled'] > 0
