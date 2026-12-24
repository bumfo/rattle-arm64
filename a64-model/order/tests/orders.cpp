// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Four things for small programs of the tiny language, to test the model and the theorem:
//
// - `Promising`: what a program can end with by `Promising.antt`, read line by line. All promises come
//   first, then each thread runs alone, as `Proofs/Alone.antt` allows.
// - `Axioms`: the same by herd7's `aarch64.cat` with `aarch64deps.cat` and `aarch64hwreqs.cat`, as far
//   as they speak of explicit accesses of one size, and with herd7's meaning of CAS.
// - `Buffers`: the same by `Buffers.antt`, and whether some run races.
// - Random programs.
//
// Usage: orders MODE [name=value ...]
//   axioms   compares Promising with Axioms
//   theorem  compares Axioms with Buffers for programs without races whose exchanges wait
//   cases    writes programs, memories and the ends of each thread for run.py
// See `main` for the names. `change=K` makes the K-th change to Promising, which a test has to notice.

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <random>
#include <set>
#include <string>
#include <tuple>
#include <unordered_set>
#include <vector>
using namespace std;

enum Kind { LDR, LDAR, STR, STLR, CASAL, COMPUTE, CBNZ };
// ldr a [b] | str a [b] | casal a b [c] | compute a f=b c d | cbnz a target=b
struct Instruction { int kind, a, b, c, d; };
const int REGISTERS = 12, WORDS = 3, VALUES = 3, MOST_THREADS = 4;
typedef vector<Instruction> Code;
typedef vector<int> Numbers;
struct Program { vector<Code> threads; int memory[WORDS]; int registers[MOST_THREADS][REGISTERS]; };
// What is left: the words, then for each thread its registers and its pc.
typedef set<Numbers> Ends;

int computed(int f, int x, int y) {
  switch (f) {
    case 0: return x;
    case 1: return x == y;
    case 2: return (x + y) % VALUES;
    case 3: return x != y;
    case 4: return 0;  // but it depends on x and y
    default: return y;
  }
}

void print(const Program& program) {
  const char* functions[] = {"first", "equal", "sum", "differ", "zero", "second"};
  for (size_t t = 0; t < program.threads.size(); t++) {
    printf("  thread %zu:", t);
    for (auto& i : program.threads[t]) switch (i.kind) {
      case LDR: printf(" ldr r%d [r%d];", i.a, i.b); break;
      case LDAR: printf(" ldar r%d [r%d];", i.a, i.b); break;
      case STR: printf(" str r%d [r%d];", i.a, i.b); break;
      case STLR: printf(" stlr r%d [r%d];", i.a, i.b); break;
      case CASAL: printf(" casal r%d r%d [r%d];", i.a, i.b, i.c); break;
      case COMPUTE: printf(" r%d = %s(r%d, r%d);", i.a, functions[i.b], i.c, i.d); break;
      case CBNZ: printf(" cbnz r%d %d;", i.a, i.b);
    }
    puts("");
  }
}

// ---------------------------------------------------------------------------------- Promising.antt

int change = 0;
bool changed(int which) { return change == which; }

struct Message {
  int by, at, value;
  bool operator<(const Message& o) const { return tie(by, at, value) < tie(o.by, o.at, o.value); }
};
typedef vector<Message> Messages;  // the one of time t stands at t - 1

struct Views {
  int pc, registers[REGISTERS], known[REGISTERS], coherent[WORDS];
  int read, written, control, acquired, released;
  int forward_time[WORDS], forward_view[WORDS];
  unsigned made;
};

struct Promising {
  const Program& program;
  const Messages& messages;
  int id;
  Ends& ends;
  int length() const { return messages.size(); }

  int latest(int time, int at) const {
    while (time > 0 && messages[time - 1].at != at) time--;
    return time;
  }
  int before_load(const Views& s, bool acquire, int needs) const {
    return max({needs, changed(1) ? 0 : s.acquired, acquire && !changed(2) ? s.released : 0});
  }
  int before_store(const Views& s, bool release, int needs) const {
    int all = max({needs, changed(3) ? 0 : s.control, changed(4) ? 0 : s.acquired});
    return release ? max({all, changed(5) ? 0 : s.read, changed(6) ? 0 : s.written}) : all;
  }
  Views after_read(Views s, bool acquire, int into, int at, int needs, int before, int stamp,
                   int value) const {
    bool forwards = stamp == s.forward_time[at] && !changed(13);
    int view = max(before, forwards ? s.forward_view[at] : stamp);
    s.registers[into] = value;
    s.known[into] = view;
    if (!changed(7)) s.coherent[at] = max(stamp, s.coherent[at]);
    s.read = max(view, s.read);
    s.control = max(needs, s.control);
    if (acquire) s.acquired = max(view, s.acquired);
    return s;
  }
  Views after_write(Views s, bool release, int at, int needs, int time) const {
    s.coherent[at] = time;
    s.written = max(time, s.written);
    if (release) s.released = max(time, s.released);
    s.forward_time[at] = time;
    s.forward_view[at] = needs;
    s.made |= 1u << time;
    return s;
  }
  // Each store that a load can take.
  void reads(const Views& s, int at, int before, function<void(int, int)> then) const {
    set<int> taken;
    for (int time = 0; time <= length(); time++) {
      if (time < before || (time < s.coherent[at] && !changed(9))) continue;
      int stamp = latest(time, at);
      if (taken.insert(stamp).second)
        then(stamp, stamp ? messages[stamp - 1].value : program.memory[at]);
    }
  }
  // Each promise that a store can keep.
  void writes(const Views& s, int at, int value, int before, function<void(int)> then) const {
    for (int time = before + 1; time <= length(); time++) {
      const Message& it = messages[time - 1];
      if (it.by == id && it.at == at && it.value == value && !(s.made >> time & 1)
          && (s.coherent[at] < time || changed(8)))
        then(time);
    }
  }

  void go(Views s) {
    const Code& code = program.threads[id];
    if (s.pc >= (int)code.size()) {
      for (int time = 1; time <= length(); time++)
        if (messages[time - 1].by == id && !(s.made >> time & 1)) return;
      Numbers end(s.registers, s.registers + REGISTERS);
      end.push_back(s.pc);
      ends.insert(end);
      return;
    }
    const Instruction i = code[s.pc];
    Views next = s;
    next.pc++;
    if (i.kind == LDR || i.kind == LDAR) {
      bool acquire = i.kind == LDAR;
      int at = s.registers[i.b], needs = s.known[i.b], before = before_load(s, acquire, needs);
      reads(s, at, before, [&](int stamp, int value) {
        go(after_read(next, acquire, i.a, at, needs, before, stamp, value));
      });
    } else if (i.kind == STR || i.kind == STLR) {
      bool release = i.kind == STLR;
      int at = s.registers[i.b], needs = max(s.known[i.b], changed(10) ? 0 : s.known[i.a]);
      writes(s, at, s.registers[i.a], before_store(s, release, needs), [&](int time) {
        Views after = after_write(next, release, at, needs, time);
        if (!changed(14)) after.control = max(s.known[i.b], s.control);
        go(after);
      });
    } else if (i.kind == CASAL) {
      int at = s.registers[i.c], needs = max(s.known[i.c], changed(15) ? s.known[i.a] : 0);
      int before = before_load(s, true, needs);
      reads(s, at, before, [&](int stamp, int value) {
        Views middle = after_read(next, !changed(11), i.a, at, needs, before, stamp, value);
        if (value != s.registers[i.a]) return go(middle);
        int all = max({s.known[i.a], s.known[i.b], s.known[i.c], middle.known[i.a]});
        writes(middle, at, s.registers[i.b], before_store(middle, true, all), [&](int time) {
          for (int other = stamp + 1; other < time; other++)
            if (messages[other - 1].at == at && messages[other - 1].by != id && !changed(12)) return;
          Views after = after_write(middle, true, at, all, time);
          after.acquired = max(time, after.acquired);
          go(after);
        });
      });
    } else if (i.kind == COMPUTE) {
      next.registers[i.a] = computed(i.b, s.registers[i.c], s.registers[i.d]);
      next.known[i.a] = max(s.known[i.c], s.known[i.d]);
      go(next);
    } else {
      next.control = max(s.known[i.a], s.control);
      if (s.registers[i.a]) next.pc = i.b;
      go(next);
    }
  }
  void run() {
    Views first;
    memset(&first, 0, sizeof first);
    copy_n(program.registers[id], REGISTERS, first.registers);
    go(first);
  }
};

// ----------------------------------------------------------------------------------- aarch64.cat

// An access. Sets of the thread's own loads are bits by `place`, its number in the thread.
struct Event {
  int thread, place, at, value;
  bool is_store, acquires, releases;
  unsigned address, data, control, picked;  // [picked: the compare register of a CAS that succeeds]
  int load_of_cas;                          // or -1
};
struct Path { vector<Event> events; Numbers end; };

// Every path through a thread, for every value that a load might find.
struct Paths {
  const Code& code;
  int thread;
  vector<Path>& all;

  void go(int pc, Numbers registers, vector<unsigned> from, unsigned control, vector<Event> events) {
    while (pc < (int)code.size() && code[pc].kind >= COMPUTE) {
      const Instruction& i = code[pc];
      if (i.kind == COMPUTE) {
        int value = computed(i.b, registers[i.c], registers[i.d]);
        unsigned both = from[i.c] | from[i.d];
        registers[i.a] = value;
        from[i.a] = both;
        pc++;
      } else {
        control |= from[i.a];
        pc = registers[i.a] ? i.b : pc + 1;
      }
    }
    if (pc >= (int)code.size()) {
      registers.push_back(pc);
      all.push_back({events, registers});
      return;
    }
    const Instruction& i = code[pc];
    int place = events.size();
    if (i.kind == STR || i.kind == STLR) {
      events.push_back({thread, place, registers[i.b], registers[i.a], true, false, i.kind == STLR,
                        from[i.b], from[i.a], control, 0, -1});
      return go(pc + 1, registers, from, control, events);
    }
    bool cas = i.kind == CASAL;
    int by = cas ? i.c : i.b, at = registers[by];
    // Dependencies go through memory too, from the thread's last store there.
    unsigned through = 0;
    for (int k = place - 1; k >= 0; k--)
      if (events[k].is_store && events[k].at == at) {
        through = events[k].address | events[k].data;
        break;
      }
    for (int value = 0; value < VALUES; value++) {
      auto more = events;
      auto after = registers;
      auto then = from;
      more.push_back({thread, place, at, value, false, i.kind != LDR, false, from[by], 0, control, 0, -1});
      after[i.a] = value;
      then[i.a] = 1u << place | through;
      if (cas && value == registers[i.a])
        more.push_back({thread, place + 1, at, registers[i.b], true, false, true, from[by], from[i.b],
                        control, from[i.a], place});
      go(pc + 1, after, then, control, more);
    }
  }
};

// `source` is the store that a load takes, or -1, and `position` a store's place in its word's order.
bool is_consistent(const vector<Event>& e, const Numbers& source, const Numbers& position) {
  int n = e.size();
  auto po = [&](int i, int j) { return e[i].thread == e[j].thread && e[i].place < e[j].place; };
  auto external = [&](int i, int j) { return e[i].thread != e[j].thread; };
  auto coherence_after = [&](int i, int j) {  // ca: `j` overwrites what `i` made or took
    if (i == j || e[i].at != e[j].at || !e[j].is_store) return false;
    int mine = e[i].is_store ? position[i] : source[i] < 0 ? 0 : position[source[i]];
    return mine < position[j];
  };
  auto local_successor = [&](int store, int load) {  // lmrs
    if (!e[store].is_store || e[load].is_store || !po(store, load) || e[store].at != e[load].at)
      return false;
    for (int k = 0; k < n; k++)
      if (e[k].is_store && e[k].at == e[store].at && po(store, k) && po(k, load)) return false;
    return true;
  };
  auto depends = [&](unsigned set, int thread, int load) {
    return !e[load].is_store && e[load].thread == thread && (set >> e[load].place & 1);
  };

  vector<unsigned> before(n, 0);  // ob
  for (int i = 0; i < n; i++)
    for (int j = 0; j < n; j++) {
      if (i == j) continue;
      bool is = false;
      if (po(i, j)) {
        int t = e[i].thread;
        is |= depends(e[j].address | e[j].data, t, i);                              // addr | data
        is |= e[j].is_store && depends(e[j].control | e[j].picked, t, i);           // ctrl; [W] | pob
        for (int k = 0; k < n; k++) {
          if (e[k].thread != t) continue;
          is |= e[j].is_store && po(k, j) && depends(e[k].address, t, i);           // addr; [M]; po; [W]
          is |= local_successor(k, j) && depends(e[k].address | e[k].data, t, i);   // ..; [M]; lmrs
          is |= e[k].load_of_cas == e[i].place && !e[i].is_store && e[j].acquires
                && local_successor(k, j);                                           // rmw; lmrs; [A]
        }
        is |= e[j].load_of_cas == e[i].place;                                       // rmw
        is |= e[i].load_of_cas >= 0;                                                // [A]; amo; [L]; po
        is |= e[i].releases && e[j].acquires;                                       // [L]; po; [A]
        is |= e[i].acquires || e[j].releases;                                       // [A]; po | po; [L]
        is |= e[i].at == e[j].at && e[j].is_store;                                  // lmws
      }
      if (external(i, j)) is |= source[j] == i || coherence_after(i, j);            // Exp-obs
      if (!e[i].is_store)                                                           // Exp-haz-ob
        for (int k = 0; k < n; k++)
          is |= !e[k].is_store && po(i, k) && e[k].at == e[i].at && external(k, j)
                && coherence_after(k, j);
      if (is) before[i] |= 1u << j;
    }
  for (int k = 0; k < n; k++)
    for (int i = 0; i < n; i++)
      if (before[i] >> k & 1) before[i] |= before[k];
  for (int i = 0; i < n; i++)
    if (before[i] >> i & 1) return false;  // external

  for (int i = 0; i < n; i++)
    for (int j = 0; j < n; j++) {
      if (!po(i, j) || e[i].at != e[j].at) continue;
      if (source[i] == j) return false;                          // coRW
      if (e[i].is_store && coherence_after(j, i)) return false;  // coWM
    }
  for (int store = 0; store < n; store++) {  // atomic
    if (e[store].load_of_cas < 0) continue;
    for (int load = 0; load < n; load++)
      if (e[load].thread == e[store].thread && e[load].place == e[store].load_of_cas)
        for (int other = 0; other < n; other++)
          if (external(other, store) && coherence_after(load, other) && e[other].at == e[store].at
              && position[other] < position[store])
            return false;
  }
  return true;
}

// ------------------------------------------------------------------------- all ends of a program

struct Search {
  const Program& program;
  Ends by_axioms, by_promises;
  vector<Messages> tried;  // every order of the stores that some paths make

  void combine(const vector<Ends>& ends, size_t thread, Numbers whole) {
    if (thread == ends.size()) { by_promises.insert(whole); return; }
    for (auto& end : ends[thread]) {
      Numbers more = whole;
      more.insert(more.end(), end.begin(), end.end());
      combine(ends, thread + 1, more);
    }
  }
  void promises(const Messages& messages) {
    vector<Ends> ends(program.threads.size());
    for (size_t t = 0; t < ends.size(); t++) {
      Promising{program, messages, (int)t, ends[t]}.run();
      if (ends[t].empty()) return;
    }
    Numbers words(program.memory, program.memory + WORDS);
    for (auto& it : messages) words[it.at] = it.value;
    combine(ends, 0, words);
  }
  void axioms(const vector<Event>& events, const vector<const Path*>& paths) {
    int n = events.size();
    vector<Numbers> stores(WORDS);
    for (int i = 0; i < n; i++) if (events[i].is_store) stores[events[i].at].push_back(i);
    Numbers source(n, -1), position(n, 0);
    function<void(int)> take = [&](int i) {
      while (i < n && events[i].is_store) i++;
      if (i < n) {
        const Event& it = events[i];
        source[i] = -1;
        if (program.memory[it.at] == it.value) take(i + 1);
        for (int store : stores[it.at])
          if (events[store].value == it.value) { source[i] = store; take(i + 1); }
        source[i] = -1;
      } else if (is_consistent(events, source, position)) {
        Numbers whole;
        for (int w = 0; w < WORDS; w++)
          whole.push_back(stores[w].empty() ? program.memory[w] : events[stores[w].back()].value);
        for (auto path : paths) whole.insert(whole.end(), path->end.begin(), path->end.end());
        by_axioms.insert(whole);
      }
    };
    function<void(int)> order = [&](int word) {
      if (word < WORDS) {
        do order(word + 1); while (next_permutation(stores[word].begin(), stores[word].end()));
      } else {
        for (auto& those : stores)
          for (size_t k = 0; k < those.size(); k++) position[those[k]] = k + 1;
        take(0);
      }
    };
    order(0);
  }
  void run(bool with_axioms, bool with_promises) {
    size_t n = program.threads.size();
    vector<vector<Path>> all(n);
    for (size_t t = 0; t < n; t++)
      Paths{program.threads[t], (int)t, all[t]}.go(
          0, Numbers(program.registers[t], program.registers[t] + REGISTERS),
          vector<unsigned>(REGISTERS, 0), 0, {});
    set<Messages> seen;
    vector<const Path*> chosen(n);
    function<void(size_t)> choose = [&](size_t t) {
      if (t < n) {
        for (auto& path : all[t]) { chosen[t] = &path; choose(t + 1); }
        return;
      }
      vector<Event> events;
      for (auto path : chosen) events.insert(events.end(), path->events.begin(), path->events.end());
      for (auto& load : events) {
        bool is_there = load.is_store || program.memory[load.at] == load.value;
        for (auto& store : events)
          is_there |= store.is_store && store.at == load.at && store.value == load.value;
        if (!is_there) return;
      }
      if (with_axioms) axioms(events, chosen);
      if (!with_promises) return;
      Messages messages;
      for (auto& it : events) if (it.is_store) messages.push_back({it.thread, it.at, it.value});
      sort(messages.begin(), messages.end());
      do if (seen.insert(messages).second) { tried.push_back(messages); promises(messages); }
      while (next_permutation(messages.begin(), messages.end()));
    };
    choose(0);
  }
};

// ------------------------------------------------------------------------------------ Buffers.antt

int only_plain_loads_race = 0, failing_exchange_drains = 0, stores_stay_in_order = 0;

struct Buffers {
  struct Store { int8_t at, value, is_plain; };
  struct Thread { int8_t pc, registers[REGISTERS], count; Store buffer[8]; uint8_t changed, plainly; };
  struct State { int8_t ram[WORDS]; Thread threads[MOST_THREADS]; };
  const Program& program;
  bool races = false;
  Ends ends;
  unordered_set<string> seen;

  void written(State& now, int by, Store it) const {
    for (int other = 0; other < (int)program.threads.size(); other++)
      if (other != by && now.ram[it.at] != it.value) {
        now.threads[other].changed |= 1 << it.at;
        if (it.is_plain) now.threads[other].plainly |= 1 << it.at;
      }
    now.ram[it.at] = it.value;
  }
  void go(const State now) {
    if (!seen.insert(string((const char*)&now, sizeof now)).second) return;
    bool is_end = true;
    for (int t = 0; t < (int)program.threads.size(); t++) {
      const Thread& it = now.threads[t];
      if (it.pc < (int)program.threads[t].size()) { is_end = false; execute(now, t); }
      for (int k = 0; k < it.count; k++) {
        is_end = false;
        bool may = k == 0 || (it.buffer[k].is_plain && !stores_stay_in_order);
        for (int older = 0; older < k; older++) may &= it.buffer[older].at != it.buffer[k].at;
        if (!may) continue;
        State next = now;
        Thread& own = next.threads[t];
        for (int m = k; m + 1 < it.count; m++) own.buffer[m] = it.buffer[m + 1];
        own.buffer[--own.count] = {0, 0, 0};
        written(next, t, it.buffer[k]);
        go(next);
      }
    }
    if (!is_end) return;
    Numbers end(now.ram, now.ram + WORDS);
    for (int t = 0; t < (int)program.threads.size(); t++) {
      end.insert(end.end(), now.threads[t].registers, now.threads[t].registers + REGISTERS);
      end.push_back(now.threads[t].pc);
    }
    ends.insert(end);
  }
  void execute(const State& now, int t) {
    const Thread& it = now.threads[t];
    const Instruction& i = program.threads[t][it.pc];
    State next = now;
    Thread& own = next.threads[t];
    own.pc++;
    if (i.kind <= LDAR || i.kind == CASAL) {
      int at = it.registers[i.kind == CASAL ? i.c : i.b];
      int found = now.ram[at];
      for (int k = 0; k < it.count; k++) if (it.buffer[k].at == at) found = it.buffer[k].value;
      if (i.kind == LDR) races |= it.changed >> at & 1;
      else if (!only_plain_loads_race) races |= it.plainly >> at & 1;
      if (i.kind != LDR) own.changed = own.plainly = 0;
      bool succeeds = i.kind == CASAL && found == it.registers[i.a];
      if (i.kind == CASAL && (succeeds || failing_exchange_drains) && it.count) return;
      own.registers[i.a] = found;
      if (succeeds) written(next, t, {(int8_t)at, it.registers[i.b], 0});
    } else if (i.kind <= STLR) {
      own.buffer[own.count++] = {it.registers[i.b], it.registers[i.a], i.kind == STR};
    } else if (i.kind == COMPUTE) {
      own.registers[i.a] = computed(i.b, it.registers[i.c], it.registers[i.d]);
    } else if (it.registers[i.a]) {
      own.pc = i.b;
    }
    go(next);
  }
  void run() {
    State first;
    memset(&first, 0, sizeof first);
    copy_n(program.memory, WORDS, first.ram);
    for (size_t t = 0; t < program.threads.size(); t++)
      copy_n(program.registers[t], REGISTERS, first.threads[t].registers);
    go(first);
  }
};

// --------------------------------------------------------------------------------- random programs

mt19937_64 source_of_chance;
int below(int n) { return source_of_chance() % n; }
bool in_hundred(int n) { return below(100) < n; }

int threads = 2, accesses = 6, most = 5;    // threads, accesses in all, accesses of a thread
int guarded = 50, loaded = 30, waits = 1;   // chances of a branch before an access and of a loaded
                                            // register as address or value; whether exchanges wait
int weights[] = {5, 3, 5, 2, 4};

// Registers 0 to 2 hold their numbers and are never changed. Some accesses are skipped by a branch on
// what was loaded, alone or with all that follows.
Program random_program() {
  Program program;
  fill_n(program.memory, WORDS, 0);
  program.threads.resize(threads);
  int left = accesses;
  for (int t = 0; t < threads; t++) {
    for (int r = 0; r < REGISTERS; r++) program.registers[t][r] = r < VALUES ? r : 0;
    Code& code = program.threads[t];
    Numbers from_memory, to_end;
    int fresh = VALUES;
    auto some = [&] { return from_memory[below(from_memory.size())]; };
    auto use_loaded = [&](int chance) { return !from_memory.empty() && in_hundred(chance); };
    for (int count = 1 + below(most); count > 0 && left > 0 && fresh + 1 < REGISTERS; count--, left--) {
      int kind = 0, total = 0;
      for (int w : weights) total += w;
      for (int pick = below(total); pick >= weights[kind];) pick -= weights[kind++];
      int guard = -1;
      if (use_loaded(guarded)) {
        int test = some();
        if (below(2)) code.push_back({CBNZ, test, (int)code.size() + 2, 0, 0}), test = 1;
        guard = code.size();
        code.push_back({CBNZ, test, 0, 0, 0});
      }
      int at = use_loaded(loaded / 3) ? some() : below(WORDS);
      int value = use_loaded(loaded) ? some() : 1 + below(VALUES - 1);
      if (kind <= LDAR) {
        code.push_back({kind, fresh, at, 0, 0});
        from_memory.push_back(fresh++);
      } else if (kind <= STLR) {
        code.push_back({kind, value, at, 0, 0});
      } else {
        int old = !from_memory.empty() && below(2) ? some() : fresh++;
        if (waits) {  // the address depends on the compare register
          code.push_back({COMPUTE, fresh, 0, at, old});
          at = fresh++;
        }
        code.push_back({CASAL, old, value, at, 0});
        from_memory.push_back(old);
      }
      if (guard < 0) continue;
      if (below(3)) code[guard].b = code.size();
      else to_end.push_back(guard);
    }
    for (int guard : to_end) code[guard].b = code.size();
  }
  return program;
}

void write_case(const Program& program, const Messages& messages, int id) {
  Ends ends;
  Promising{program, messages, id, ends}.run();
  if (ends.empty() && below(4)) return;
  printf("%d |", id);
  for (int word : program.memory) printf(" %d", word);
  printf(" |");
  for (int it : program.registers[id]) printf(" %d", it);
  printf(" |");
  for (auto& it : messages) printf(" %d,%d,%d", it.by, it.at, it.value);
  printf(" |");
  for (auto& i : program.threads[id]) printf(" %d,%d,%d,%d,%d", i.kind, i.a, i.b, i.c, i.d);
  printf(" |");
  for (auto& end : ends)
    for (size_t k = 0; k < end.size(); k++) printf("%s%d", k ? "," : " ", end[k]);
  puts("");
}

int main(int count, char** arguments) {
  string mode = count > 1 ? arguments[1] : "";
  int programs = 1000, seed = 1;
  map<string, int*> names = {
      {"programs", &programs}, {"seed", &seed}, {"threads", &threads}, {"accesses", &accesses},
      {"most", &most}, {"guarded", &guarded}, {"loaded", &loaded}, {"waits", &waits},
      {"change", &change}, {"ldr", weights}, {"ldar", weights + 1}, {"str", weights + 2},
      {"stlr", weights + 3}, {"casal", weights + 4}, {"only_plain_loads_race", &only_plain_loads_race},
      {"failing_exchange_drains", &failing_exchange_drains},
      {"stores_stay_in_order", &stores_stay_in_order}};
  bool is_known = mode == "axioms" || mode == "theorem" || mode == "cases";
  for (int k = 2; k < count; k++) {
    string it = arguments[k];
    size_t equal = it.find('=');
    is_known &= equal != string::npos && names.count(it.substr(0, equal));
    if (is_known) *names[it.substr(0, equal)] = atoi(it.c_str() + equal + 1);
  }
  if (!is_known || threads > MOST_THREADS || accesses > 8) {
    puts("usage: orders axioms|theorem|cases [name=value ...], with at most 4 threads and 8 accesses");
    return 2;
  }
  source_of_chance.seed(seed);
  int met = 0, several = 0, wrong = 0;
  for (int k = 0; k < programs; k++) {
    Program program = random_program();
    Search arm{program, {}, {}, {}};
    if (mode == "cases") {
      arm.run(false, true);
      for (int n = 0; n < 2 && !arm.tried.empty(); n++) {
        const Messages& messages = arm.tried[below(arm.tried.size())];
        for (int t = 0; t < threads; t++) write_case(program, messages, t);
      }
      continue;
    }
    Buffers buffers{program, false, {}, {}};
    if (mode == "theorem") {
      buffers.run();
      if (buffers.races) continue;
    }
    met++;
    arm.run(true, mode == "axioms");
    several += arm.by_axioms.size() > 1;
    bool good = mode == "axioms"
        ? arm.by_axioms == arm.by_promises
        : includes(buffers.ends.begin(), buffers.ends.end(), arm.by_axioms.begin(), arm.by_axioms.end());
    if (!good && wrong++ == 0) print(program);
  }
  if (mode == "cases") return 0;
  printf("%s: %d programs, compared %d, with several ends %d, wrong %d\n", mode.c_str(), programs, met,
         several, wrong);
  return wrong ? 1 : 0;
}
