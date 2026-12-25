# Copyright 2026 The rattle-arm64 authors
# SPDX-License-Identifier: Apache-2.0
"""Arm's rules for the order of accesses, applied to what the model says of each instruction: the kinds of its requests,
and the registers in `uses`. order.py and kinds.py compare this with herd7.

The rules are those of aarch64.cat in herd7 7.59, for accesses that overlap wholly or not at all. The names in quotes
below are from there. All sets of events are numbers with one bit for each event."""

import itertools

# The kinds of requests, as Alone.antt numbers them.
LOAD, ACQUIRE, ACQUIRE_PC, STORE, RELEASE, UPDATE, ALL, LOADS, STORES, INSTRUCTIONS = range(10)
BARRIERS = (ALL, LOADS, STORES, INSTRUCTIONS)
# An `update` that doesn't store, and one without order, which no request of the model is.
FAILED, RELAXED, RELAXED_FAILED = 10, 11, 12


class Kind:
    def __init__(self, reads=False, writes=False, acquires=False, waits=False, releases=False):
        self.reads, self.writes = reads, writes
        # Whether later accesses wait for the load, whether the load waits for earlier stores that release, and whether
        # the store waits for all earlier accesses.
        self.acquires, self.waits, self.releases = acquires, waits, releases


KINDS = {
    LOAD: Kind(reads=True),
    ACQUIRE: Kind(reads=True, acquires=True, waits=True),
    ACQUIRE_PC: Kind(reads=True, acquires=True),
    STORE: Kind(writes=True),
    RELEASE: Kind(writes=True, releases=True),
    UPDATE: Kind(reads=True, writes=True, acquires=True, waits=True, releases=True),
    FAILED: Kind(reads=True, acquires=True, waits=True),
    RELAXED: Kind(reads=True, writes=True),
    RELAXED_FAILED: Kind(reads=True),
}


class Event:
    """A load or a store. `request` is the instruction's number in its thread and the request's in the instruction."""
    def __init__(self, request, is_write, place):
        self.request, self.is_write, self.place = request, is_write, place

    def __repr__(self):
        return f"{'W' if self.is_write else 'R'}{self.request}:{self.place}"


def bits(mask):
    while mask:
        low = mask & -mask
        yield low.bit_length() - 1
        mask ^= low


def closed(before):
    """`before[i]` are the events before event i. Makes that transitive, where each comes from earlier events."""
    for i, mask in enumerate(before):
        for j in bits(mask):
            before[i] |= before[j]
    return before


def local_order(steps, kinds=KINDS):
    """The events of one thread and, for each, the events that are before it by "local-hw-reqs". Each step is an
    instruction: its requests, as pairs of a kind and a place, and its uses, as uses.uses_of gives them."""
    events, before, picked_for = [], [], []
    # Which loads a register comes from, by data and only by a choice: "dtrm" and "pick-dtrm".
    registers = {}
    # What all later accesses wait for, all later stores, and all later accesses after an ISB.
    always = stores_wait = after_isb = 0
    is_read = is_write = releasing = 0
    last = {}

    def sources(names):
        data = pick = 0
        for name in names:
            d, p = registers.get(name, (0, 0))
            data, pick = data | d, pick | p
        return data, pick

    def add(request, writes, place, waits_for, chosen_by=0):
        events.append(Event(request, writes, place))
        before.append(waits_for)
        picked_for.append(chosen_by)
        return 1 << len(events) - 1

    for n, (requests, (address, stored, results, target)) in enumerate(steps):
        by_address, by_choice = sources(address)
        earlier = (1 << len(events)) - 1
        loaded, stored = [], iter(stored)
        new_always = 0
        for m, (kind, place) in enumerate(requests):
            if kind in BARRIERS:
                kind = kinds.get(kind, kind)
            if kind == ALL:
                always |= earlier
            elif kind == LOADS:
                always |= earlier & is_read
            elif kind == STORES:
                stores_wait |= earlier & is_write
            elif kind == INSTRUCTIONS:
                always |= after_isb
            if kind in BARRIERS:
                continue
            k, read, there = kinds[kind], 0, last.get(place)
            if k.reads:
                wait, pick, data = always | by_address, by_choice, by_address
                if there:
                    # From an earlier store of the thread to the place: "lmrs".
                    wait |= there[0]
                    data |= there[0]
                    pick |= there[1]
                    if k.acquires:
                        wait |= there[2]
                if k.waits:
                    wait |= releasing & earlier
                if k.releases and not k.writes:
                    wait |= earlier  # Only as a mistake.
                read = add((n, m), False, place, wait, there[1] if there else 0)
                is_read |= read
                loaded.append((data | read, pick))
                if k.acquires:
                    new_always |= read
            if k.writes:
                part = next(stored)
                data, pick = sources(part[0])
                chosen, chosen_more = sources(part[1])
                data, pick = data | by_address, pick | chosen | chosen_more | by_choice
                same = sum(1 << i for i, e in enumerate(events) if e.place == place)
                wait = always | stores_wait | data | pick | same | read
                if k.releases:
                    wait |= earlier
                write = add((n, m), True, place, wait)
                is_write |= write
                last[place] = data, pick, read
                if k.releases:
                    releasing |= write
                    if k.reads and k.acquires:
                        new_always |= write
        always |= new_always
        new = {}
        for to, source, picked, loads in results:
            data, pick = sources(source)
            chosen, chosen_more = sources(picked)
            pick |= chosen | chosen_more
            for i in loads:
                data, pick = data | loaded[i][0], pick | loaded[i][1]
            new[to] = data, pick
        registers |= new
        data, pick = sources(target)
        if requests:
            data, pick = data | by_address, pick | by_choice
        # A branch, or an address: all later stores wait, and all later accesses after an ISB.
        stores_wait |= data | pick
        after_isb |= data | pick
    closed(before)
    # "pick-lob": a store also waits for a load that chose what an earlier load finds in a store of its thread, if it
    # waits for that earlier load.
    for i, e in enumerate(events):
        if e.is_write:
            for j in bits(before[i]):
                before[i] |= picked_for[j]
    return events, closed(before)


def is_acyclic(after):
    """`after[i]` are the events that come after event i."""
    left = (1 << len(after)) - 1
    while left:
        ends = 0
        for i in bits(left):
            if not after[i] & left:
                ends |= 1 << i
        if not ends:
            return False
        left &= ~ends
    return True


class Access:
    """An access of a small program. `value` is what a store puts there, or a function from the old number to the new one
    or None. `shown` says whether the program shows what was loaded."""
    def __init__(self, kind, place, uses, value=None, shown=True):
        self.kind, self.place, self.uses, self.value, self.shown = kind, place, uses, value, shown


def final_states(threads, kinds=KINDS, start=0):
    """All pairs of the numbers loaded and of the numbers in memory at the end that Arm's rules allow, and the places of
    the latter. A thread is a list of `Access`es, barriers (numbers) and uses of instructions without requests."""
    accesses, places = [], []
    for t, thread in enumerate(threads):
        for n, a in enumerate(thread):
            if isinstance(a, Access):
                accesses.append((t, n, a))
                if a.place not in places:
                    places.append(a.place)
    reads = [i for i, (_, _, a) in enumerate(accesses) if KINDS[a.kind].reads]
    writes = [i for i, (_, _, a) in enumerate(accesses) if KINDS[a.kind].writes]
    choices = [[None] + [w for w in writes if w != r and accesses[w][2].place == accesses[r][2].place] for r in reads]
    orders, found = {}, set()
    for chosen in itertools.product(*choices):
        source = dict(zip(reads, chosen))
        loaded = numbers(accesses, reads, source, start)
        if loaded is None:
            continue
        put = {w: accesses[w][2].value for w in writes}
        put = {w: v(loaded[w]) if callable(v) else v for w, v in put.items()}
        storing = {w for w, v in put.items() if v is not None}
        local = []
        for t, thread in enumerate(threads):
            fails = tuple(i for i, (u, _, _) in enumerate(accesses) if u == t and i in put and i not in storing)
            if (t, fails) not in orders:
                orders[t, fails] = local_order(steps_of(thread, {accesses[i][1] for i in fails}), kinds)
            local.append(orders[t, fails])
        for memory in itertools.product(*(itertools.permutations(w for w in storing if accesses[w][2].place == p)
                                          for p in places)):
            if allowed(accesses, local, source, dict(zip(places, memory))):
                shown = tuple(loaded[r] for r in reads if accesses[r][2].shown)
                end = tuple(put[m[-1]] if m else start for m in memory)
                found.add((shown, end))
    return found, places


def numbers(accesses, reads, source, start):
    """What each load gives, or None if a source doesn't store, or if loads and stores wait for one another."""
    loaded, left = {}, list(reads)
    while left:
        rest = []
        for r in left:
            w = source[r]
            value = start if w is None else accesses[w][2].value
            if callable(value):
                if w not in loaded:
                    rest.append(r)
                    continue
                value = value(loaded[w])
                if value is None:
                    return None
            loaded[r] = value
        if len(rest) == len(left):
            return None
        left = rest
    return loaded


def steps_of(thread, fails):
    steps = []
    for n, a in enumerate(thread):
        if isinstance(a, Access):
            failed = RELAXED_FAILED if a.kind == RELAXED else FAILED
            steps.append(([(failed if n in fails else a.kind, a.place)], a.uses))
        elif isinstance(a, int):
            steps.append(([(a, None)], ([], [], [], [])))
        else:
            steps.append(([], a))
    return steps


def allowed(accesses, local, source, memory):
    """Whether an execution is one, by the axioms "internal", "atomic" and "external"."""
    rank = {w: i + 1 for order in memory.values() for i, w in enumerate(order)}
    number = {(t, n): i for i, (t, n, _) in enumerate(accesses)}
    events = [(t, number[t, e.request[0]], e) for t, (order, _) in enumerate(local) for e in order]
    # A load stands in the order of the stores to its place right after its source.
    at = [2 * rank[i] if e.is_write else 2 * rank.get(source[i], 0) + 1 for _, i, e in events]
    for i, w in source.items():
        if i in rank and rank[i] != rank.get(w, 0) + 1:
            return False
    after, first = [0] * len(events), 0
    for order, before in local:
        for i, mask in enumerate(before):
            for j in bits(mask):
                after[first + j] |= 1 << first + i
        first += len(order)
    for i, (t, m, e) in enumerate(events):
        for j, (u, n, f) in enumerate(events):
            if e.place != f.place or i == j:
                continue
            if t == u:
                if i < j and at[i] > at[j]:
                    return False
            # From a store to the loads that see it, and from each access to all later stores.
            elif at[i] < at[j] if f.is_write else e.is_write and at[i] + 1 == at[j]:
                after[i] |= 1 << j
    return is_acyclic(after)
