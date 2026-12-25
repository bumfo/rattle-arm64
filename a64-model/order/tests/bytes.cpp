// Copyright 2026 The rattle-arm64 authors
// SPDX-License-Identifier: Apache-2.0

// Small programs of the language of `bytes/ByteOrder/Language.antt`, with accesses of 1, 2, 4 and 8 bytes
// that overlap, to test the model and the theorem:
//
// - `Promising`: what a program can end with by `Promising.antt`, read line by line. All promises come
//   first, then each thread runs alone, as `Proofs/Alone.antt` allows.
// - `Axioms`: the same by herd7's `aarch64.cat` with `aarch64deps.cat`, `aarch64util.cat` and
//   `aarch64hwreqs.cat`, as far as they speak of explicit accesses and DMB, and with herd7's meaning of
//   CAS. Each access is one event for each byte. Those of an access that others see as a whole are one
//   `sca-class`.
// - `Buffers`: the same by `Buffers.antt`, and whether each state is calm by `Statement.antt`.
// - Random programs.
//
// Usage: bytes MODE [name=value ...]
//   axioms   compares Promising with Axioms: equal, or no fewer ends by Promising with hazard=0, picks=0
//            or lse2=1
//   theorem  compares Axioms with Buffers for programs without races whose exchanges wait
//   cases    writes programs, memories and the ends of each thread for bytes.py
//   litmus   writes programs for herd7 and their ends by Axioms into the folder of the last argument
//   read     reads programs from herd.py, one in a line, and writes their ends by Axioms
//   threads  the same for instructions.py, with some memories and the ends of each thread by Promising
// See `main` for the names. `change=K` makes the K-th change to Promising, which a test has to notice.

#include <algorithm>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <random>
#include <set>
#include <sstream>
#include <string>
#include <tuple>
#include <unordered_set>
#include <vector>
using namespace std;

enum Kind { LOAD, STORE, UPDATE, FENCE, COMPUTE, CBNZ, CHOOSE };
enum { PLAIN, ACQUIRES, ACQUIRES_PC };  // of a load
enum { RELEASES = 1 };                  // of a store
enum { CAS, SWP, ADD };                 // of an update
enum { FULL, LOADS, STORES };           // of a fence
const char* kind_names[] = {"load", "store", "update", "fence", "compute", "cbnz", "choose"};
const char* how_names[][3] = {{"plain", "acquires", "acquires_pc"}, {"plain", "releases", ""},
                              {"cas", "swp", "add"}, {"full", "loads", "stores"}, {"", "", ""}, {"", "", ""},
                              {"", "", ""}};

// load: `into` = the bytes at register `base` + `offset`
// store: the low bytes of `first` go there
// update: `into` gets what was there. CAS compares with `first` and stores `second`, SWP and ADD use `first`
// compute: `into` = f(first, second)
// cbnz: to `target` if `first` isn't 0
// choose: `into` = `second` if `first` isn't 0, else `base`. A CSEL after a comparison of `first` with 0
// `joined`: the second access of a pair, whose first access is the instruction before.
struct Instruction {
  int kind = 0, how = 0, into = 0, bytes = 0, base = 0, offset = 0, first = 0, second = 0, f = 0, target = 0;
  bool joined = false;
};
#ifndef MEMORY_SIZE
#define MEMORY_SIZE 8
#endif
#ifndef REGISTER_COUNT
#define REGISTER_COUNT 14
#endif
const int REGISTERS = REGISTER_COUNT, MEMORY = MEMORY_SIZE, MOST_THREADS = 4;
typedef uint64_t Number;
typedef vector<Instruction> Code;
typedef vector<Number> Numbers;
struct Program { vector<Code> threads; Number registers[MOST_THREADS][REGISTERS]; };
// What is left: the bytes of memory, then for each thread its registers and its pc.
typedef set<Numbers> Ends;

Number byte_of(Number value, int place) { return value >> 8 * place & 255; }
Number low(Number value, int bytes) { return bytes == 8 ? value : value & ((1ull << 8 * bytes) - 1); }

const char* functions[] = {"first", "equal", "sum", "differ", "zero", "second", "first_after_second", "lowest_bit",
                           "first_alone"};
const int LOWEST_BIT = 7;
const int ALONE = 8;  // the value of x, but nothing that uses it depends on x
Number computed(int f, Number x, Number y) {
  switch (f) {
    case 0: return x;
    case 1: return x == y;
    case 2: return low(x + y, 4);
    case 3: return x != y;
    case 4: return 0;  // but it depends on x and y
    case 5: return y;
    case LOWEST_BIT: return x & 1;
    default: return x;  // but it depends on y
  }
}
bool uses_second(const Instruction& i) { return i.kind == COMPUTE || (i.kind == UPDATE && i.how == CAS); }
// What an update stores, or false.
bool updates(const Instruction& i, Number found, const Number* registers, Number& value) {
  if (i.how == CAS && low(registers[i.first], i.bytes) != found) return false;
  value = i.how == CAS ? registers[i.second] : i.how == SWP ? registers[i.first] : found + registers[i.first];
  value = low(value, i.bytes);
  return true;
}
bool is_whole(const Instruction& i, int at) {
  return at % i.bytes == 0 || i.kind == UPDATE || (i.kind != FENCE && i.how != PLAIN);
}

void print(const Program& program) {
  for (size_t t = 0; t < program.threads.size(); t++) {
    printf("  thread %zu:", t);
    for (auto& i : program.threads[t]) {
      printf(" %s", i.joined ? "+ " : "");
      switch (i.kind) {
        case LOAD: printf("%s%d r%d [r%d + %d];", i.how == PLAIN ? "ldr" : i.how == ACQUIRES ? "ldar" : "ldapr",
                          i.bytes, i.into, i.base, i.offset); break;
        case STORE: printf("%s%d r%d [r%d + %d];", i.how == PLAIN ? "str" : "stlr", i.bytes, i.first, i.base,
                           i.offset); break;
        case UPDATE:
          printf("%s%d r%d r%d", i.how == CAS ? "casal" : i.how == SWP ? "swpal" : "ldaddal", i.bytes, i.into,
                 i.first);
          if (i.how == CAS) printf(" r%d", i.second);
          printf(" [r%d + %d];", i.base, i.offset);
          break;
        case FENCE: printf("dmb %s;", how_names[FENCE][i.how]); break;
        case COMPUTE: printf("r%d = %s(r%d, r%d);", i.into, functions[i.f], i.first, i.second); break;
        case CBNZ: printf("cbnz r%d %d;", i.first, i.target); break;
        case CHOOSE: printf("r%d = r%d ? r%d : r%d;", i.into, i.first, i.second, i.base);
      }
    }
    puts("");
  }
  printf("  registers of each thread at the start:");
  for (int r = 0; r < REGISTERS; r++) if (program.registers[0][r]) printf(" r%d=%" PRIx64, r, program.registers[0][r]);
  puts("");
}

// ---------------------------------------------------------------------------------- Promising.antt

// The axioms have two rules that the model leaves out, and so it allows more. With `hazard` and `picks` they
// are added here.
// `hazard` (`Exp-haz-ob` with `sca-class`): once a load has read a byte, a later load that reads it too takes
// none of its other bytes from before what the first one needed. The model's source leaves it out too.
// `picks` (`pick-lob`): a load may take its value from a store of its own thread, whose data a CSEL chose. What
// decided the choice then comes before each store that a barrier or a release puts after that load.
int hazard = 1, picks = 1;

int change = 0;
bool changed(int which) { return change == which; }

struct Write {
  int at, bytes; Number value;
  bool covers(int address) const { return at <= address && address < at + bytes; }
  Number byte(int address) const { return byte_of(value, address - at); }
};
struct Message {
  int by; Write write;
  auto key() const { return make_tuple(by, write.at, write.bytes, write.value); }
  bool operator<(const Message& o) const { return key() < o.key(); }
};
typedef vector<Message> Messages;  // the one of time t stands at t - 1

vector<Write> parts(bool whole, Write it) {
  if (whole) return {it};
  vector<Write> all;
  for (int k = 0; k < it.bytes; k++) all.push_back({it.at + k, 1, byte_of(it.value, k)});
  return all;
}

struct Views {
  int pc; Number registers[REGISTERS]; int known[REGISTERS], rests[REGISTERS], coherent[MEMORY];
  int read, written, control, acquired, released, stored;
  int forward_time[MEMORY], forward_view[MEMORY], forward_rests[MEMORY];
  int loaded[MEMORY];  // for `hazard`: what the loads of a byte needed
  int rested;          // for `picks`: what the values of all loads rest on, so no less than `read`
  unsigned made;
};

struct Promising {
  const Program& program;
  const Messages& messages;
  int id;
  Ends& ends;
  int length() const { return messages.size(); }

  int latest(int time, int address) const {
    while (time > 0 && !messages[time - 1].write.covers(address)) time--;
    return time;
  }
  Number seen(int stamp, int address) const { return stamp ? messages[stamp - 1].write.byte(address) : 0; }

  int before_load(const Views& s, int how, int needs) const {
    return max({needs, changed(1) ? 0 : s.acquired,
                (changed(20) ? how != PLAIN : how == ACQUIRES) && !changed(2) ? s.released : 0});
  }
  int before_store(const Views& s, bool release, int rests) const {
    int all = max({rests, release && picks && !changed(5) ? s.rested : 0, changed(3) ? 0 : s.control,
                   changed(4) ? 0 : s.acquired, changed(16) ? 0 : s.stored});
    return release ? max({all, changed(5) ? 0 : s.read, changed(6) ? 0 : s.written}) : all;
  }
  // Each way to read the bytes: the stamps of all, and the time if they have one.
  void reads(const Views& s, bool whole, int bytes, int at, int before,
             function<void(const vector<int>&)> then) const {
    set<vector<int>> all;
    auto stamp = [&](int time, int address) {
      int moment = changed(17) ? time : max(time, s.forward_time[address]);
      if (moment < s.coherent[address] && !changed(9)) return -1;
      return latest(moment, address);
    };
    if (whole != changed(18)) {
      int first = before;
      for (int k = 0; k < bytes && hazard; k++) first = max(first, s.loaded[at + k]);
      for (int time = first; time <= length(); time++) {
        vector<int> stamps;
        for (int k = 0; k < bytes; k++) stamps.push_back(stamp(time, at + k));
        if (*min_element(stamps.begin(), stamps.end()) >= 0) all.insert(stamps);
      }
    } else {
      vector<int> stamps;
      function<void(int)> go = [&](int k) {
        if (k == bytes) { all.insert(stamps); return; }
        set<int> here;
        for (int time = before; time <= length(); time++) here.insert(stamp(time, at + k));
        for (int it : here) if (it >= 0) { stamps.push_back(it); go(k + 1); stamps.pop_back(); }
      };
      go(0);
    }
    for (auto& stamps : all) then(stamps);
  }
  Number found(const vector<int>& stamps, int at) const {
    Number value = 0;
    for (size_t k = 0; k < stamps.size(); k++) value |= seen(stamps[k], at + k) << 8 * k;
    return value;
  }
  Views after_read(Views s, bool whole, bool acquire, int into, int at, int address_rests, int before,
                   const vector<int>& stamps) const {
    int view = before, rests = address_rests;
    for (size_t k = 0; k < stamps.size(); k++) {
      int address = at + k;
      bool is_own = stamps[k] == s.forward_time[address];
      view = max(view, is_own && !changed(13) ? s.forward_view[address] : stamps[k]);
      if (is_own && !changed(25)) rests = max(rests, s.forward_rests[address]);
    }
    rests = max(rests, view);
    int needed = before;
    auto forwards = [&](int k) { return stamps[k] == s.forward_time[at + k]; };
    for (size_t k = 0; k < stamps.size() && whole; k++) if (!forwards(k)) needed = max(needed, stamps[k]);
    for (size_t k = 0; k < stamps.size(); k++)
      s.loaded[at + k] = max({s.loaded[at + k], needed, forwards(k) ? s.forward_view[at + k] : stamps[k]});
    s.registers[into] = found(stamps, at);
    s.known[into] = view;
    s.rests[into] = rests;
    s.rested = max(rests, s.rested);
    for (size_t k = 0; k < stamps.size(); k++)
      if (!changed(7)) s.coherent[at + k] = max(stamps[k], s.coherent[at + k]);
    s.read = max(view, s.read);
    s.control = max(address_rests, s.control);
    if (acquire) s.acquired = max(view, s.acquired);
    if (acquire && !changed(26)) s.control = max(rests, s.control);
    return s;
  }
  bool may_write(const Views& s, int before, const Write& it, int time) const {
    const Message& there = messages[time - 1];
    if (there.by != id || there.write.at != it.at || there.write.bytes != it.bytes || there.write.value != it.value
        || (s.made >> time & 1) || before >= time) return false;
    for (int k = 0; k < it.bytes; k++) if (s.coherent[it.at + k] >= time && !changed(8)) return false;
    return true;
  }
  Views after_write(Views s, bool release, const Write& it, int needs, int rests, int time) const {
    for (int k = 0; k < it.bytes; k++) {
      s.coherent[it.at + k] = time;
      s.forward_time[it.at + k] = time;
      s.forward_view[it.at + k] = needs;
      s.forward_rests[it.at + k] = rests;
    }
    s.written = max(time, s.written);
    if (release) s.released = max(time, s.released);
    s.made |= 1u << time;
    return s;
  }
  void make_all(const vector<Write>& writes, size_t k, bool release, int before, int needs, int rests,
                const Views& s, function<void(const Views&)> then) const {
    if (k == writes.size()) return then(s);
    for (int time = 1; time <= length(); time++)
      if (may_write(s, before, writes[k], time))
        make_all(writes, k + 1, release, before, needs, rests,
                 after_write(s, release, writes[k], needs, rests, time), then);
  }

  void go(const Views& s) {
    const Code& code = program.threads[id];
    if (s.pc >= (int)code.size()) {
      for (int time = 1; time <= length(); time++)
        if (messages[time - 1].by == id && !(s.made >> time & 1)) return;
      Numbers end(s.registers, s.registers + REGISTERS);
      end.push_back(s.pc);
      ends.insert(end);
      return;
    }
    const Instruction& i = code[s.pc];
    Views next = s;
    next.pc++;
    int at = s.registers[i.base] + i.offset, address_needs = s.known[i.base];
    int address_rests = s.rests[i.base];
    if (i.kind == LOAD) {
      int before = before_load(s, i.how, address_needs);
      reads(s, is_whole(i, at), i.bytes, at, before, [&](const vector<int>& stamps) {
        go(after_read(next, is_whole(i, at), i.how != PLAIN, i.into, at, address_rests, before, stamps));
      });
    } else if (i.kind == STORE) {
      bool release = i.how == RELEASES;
      int needs = max(address_needs, changed(10) ? 0 : s.known[i.first]);
      int rests = max({needs, address_rests, changed(10) || changed(27) ? 0 : s.rests[i.first]});
      auto writes = parts(is_whole(i, at), {at, i.bytes, low(s.registers[i.first], i.bytes)});
      make_all(writes, 0, release, before_store(s, release, rests), needs, rests, next, [&](Views after) {
        if (!changed(14)) after.control = max(address_rests, s.control);
        go(after);
      });
    } else if (i.kind == UPDATE) {
      int uses = max(s.known[i.first], uses_second(i) ? s.known[i.second] : 0);
      int uses_rest = max(s.rests[i.first], uses_second(i) ? s.rests[i.second] : 0);
      int needs = max(address_needs, changed(15) ? uses : 0);
      int before = before_load(s, ACQUIRES, needs);
      reads(s, true, i.bytes, at, before, [&](const vector<int>& stamps) {
        Views middle = after_read(next, true, !changed(11), i.into, at, address_rests, before, stamps);
        Number value;
        if (!updates(i, middle.registers[i.into], s.registers, value)) return go(middle);
        int all = max({uses, address_needs, middle.known[i.into]});
        int all_rest = max({uses_rest, address_rests, middle.rests[i.into]});
        Write write = {at, i.bytes, value};
        for (int time = 1; time <= length(); time++) {
          if (!may_write(middle, before_store(middle, true, all_rest), write, time)) continue;
          bool quiet = true;
          for (int k = 0; k < i.bytes; k++)
            for (int other = stamps[k] + 1; other < time; other++)
              quiet &= messages[other - 1].by == id || !messages[other - 1].write.covers(at + k);
          if (!quiet && !changed(12)) continue;
          Views after = after_write(middle, true, write, all, all_rest, time);
          if (!changed(19)) after.acquired = max(time, after.acquired);
          go(after);
        }
      });
    } else if (i.kind == FENCE) {
      if (i.how == FULL) next.acquired = max({s.acquired, changed(21) ? 0 : s.read, changed(22) ? 0 : s.written});
      else if (i.how == LOADS) next.acquired = max(s.acquired, changed(23) ? 0 : s.read);
      else next.stored = max(s.stored, changed(24) ? 0 : s.written);
      if (i.how != STORES && picks && !changed(i.how == FULL ? 21 : 23)) next.control = max(s.control, s.rested);
      go(next);
    } else if (i.kind == COMPUTE) {
      next.registers[i.into] = computed(i.f, s.registers[i.first], s.registers[i.second]);
      next.known[i.into] = i.f == ALONE ? 0 : max(s.known[i.first], s.known[i.second]);
      next.rests[i.into] = i.f == ALONE ? 0 : max(s.rests[i.first], s.rests[i.second]);
      go(next);
    } else if (i.kind == CHOOSE) {
      int chosen = s.registers[i.first] ? i.second : i.base;
      next.registers[i.into] = s.registers[chosen];
      next.known[i.into] = max(s.known[chosen], changed(28) ? s.known[i.first] : 0);
      next.rests[i.into] = max(s.rests[chosen], changed(29) ? 0 : s.rests[i.first]);
      go(next);
    } else {
      next.control = max(s.rests[i.first], s.control);
      if (s.registers[i.first]) next.pc = i.target;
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

// One byte of an access. Sets of the thread's own loads are bits by `access`, its number in the thread.
struct Event {
  int thread, access, line, unit, at;  // `line` is the instruction, `unit` the `sca-class`
  Number value;
  bool is_store, acquires, acquires_pc, releases;
  // The loads that it depends on: through its address and its data. Then the same with loads that only decided
  // what a CSEL chose [pick dependencies]: through its address, through all that its value comes from, and, of a
  // store, through what decided that it is made, too: branches and the compare register of a CAS.
  unsigned address, data;
  unsigned address_picks, picks, waits;
  int load_of;                              // the access of the load of its atomic operation, or -1
  int full, loads, stores;                  // how many barriers of each kind stand before it in its thread
};
// FEAT_LSE2, which herd7's `-variant unaligned` takes for granted: others see an access that isn't aligned as a
// whole too. The model doesn't rely on it.
int lse2 = 0;

struct Path { vector<Event> events; vector<Write> writes; Numbers end; };

const size_t MOST_PATHS = 3000;  // of one thread

// Every path through a thread, for every value that a load might find.
struct Paths {
  const Code& code;
  int thread;
  const vector<set<Number>>& values;  // those that each byte might have
  vector<Path>& all;

  struct State {
    int pc = 0, line = 0, accesses = 0, full = 0, loads = 0, stores = 0;
    Numbers registers;
    vector<unsigned> from, picks;
    unsigned control = 0;  // [ctrl and pick-ctrl-dep]
    vector<Event> events;
    vector<Write> writes;
  };
  void add(State& s, bool store, bool whole, int bytes, int at, Number value, Event like) const {
    like.thread = thread; like.access = s.accesses++; like.is_store = store; like.line = s.line;
    if (store) like.waits |= like.picks | s.control;
    like.full = s.full; like.loads = s.loads; like.stores = s.stores;
    for (int k = 0; k < bytes; k++) {
      like.unit = like.access * 8 + (whole || lse2 ? 0 : k);
      like.at = at + k;
      like.value = byte_of(value, k);
      s.events.push_back(like);
    }
    if (store) for (auto& it : parts(whole, {at, bytes, value})) s.writes.push_back(it);
  }
  void go(State s) const {
    if (s.pc >= (int)code.size()) {
      s.registers.push_back(s.pc);
      all.push_back({s.events, s.writes, s.registers});
      return;
    }
    const Instruction& i = code[s.pc++];
    if (!i.joined) s.line++;
    if (i.kind == COMPUTE) {
      unsigned both = s.from[i.first] | s.from[i.second], both_picks = s.picks[i.first] | s.picks[i.second];
      s.registers[i.into] = computed(i.f, s.registers[i.first], s.registers[i.second]);
      s.picks[i.into] = i.f == ALONE ? 0 : both_picks;
      s.from[i.into] = i.f == ALONE ? 0 : both;
      return go(s);
    }
    if (i.kind == CHOOSE) {
      int chosen = s.registers[i.first] ? i.second : i.base;
      unsigned all = s.picks[chosen] | s.picks[i.first];
      s.from[i.into] = s.from[chosen];
      s.registers[i.into] = s.registers[chosen];
      s.picks[i.into] = all;
      return go(s);
    }
    if (i.kind == CBNZ) {
      s.control |= s.picks[i.first];
      if (s.registers[i.first]) s.pc = i.target;
      return go(s);
    }
    if (i.kind == FENCE) {
      (i.how == FULL ? s.full : i.how == LOADS ? s.loads : s.stores)++;
      return go(s);
    }
    int at = s.registers[i.base] + i.offset;
    if (at < 0 || at + i.bytes > MEMORY) return;
    bool whole = is_whole(i, at);
    Event like{};
    like.address = s.from[i.base];
    like.address_picks = like.picks = s.picks[i.base];
    like.load_of = -1;
    if (i.kind == STORE) {
      like.releases = i.how == RELEASES;
      like.data = s.from[i.first];
      like.picks |= s.picks[i.first];
      add(s, true, whole, i.bytes, at, low(s.registers[i.first], i.bytes), like);
      return go(s);
    }
    // Dependencies go through memory too, from the thread's last store there.
    unsigned through = 0, through_picks = 0;
    for (int k = 0; k < i.bytes; k++)
      for (int e = (int)s.events.size() - 1; e >= 0; e--)
        if (s.events[e].is_store && s.events[e].at == at + k && s.events[e].line < s.line) {
          through |= s.events[e].address | s.events[e].data;
          through_picks |= s.events[e].picks;
          break;
        }
    function<void(int, Number)> guess = [&](int k, Number value) {
      if (all.size() > MOST_PATHS) return;
      if (k < i.bytes) {
        for (Number it : values[at + k]) guess(k + 1, value | it << 8 * k);
        return;
      }
      State next = s;
      Event load = like;
      load.acquires = i.kind == UPDATE || i.how == ACQUIRES;
      load.acquires_pc = i.kind == LOAD && i.how == ACQUIRES_PC;
      load.picks |= through_picks;
      int access = next.accesses;
      add(next, false, whole, i.bytes, at, value, load);
      Number stored;
      if (i.kind == UPDATE && updates(i, value, s.registers.data(), stored)) {
        Event store = like;
        store.releases = true;
        store.data = i.how == CAS ? s.from[i.second] : s.from[i.first];
        store.picks |= i.how == CAS ? s.picks[i.second] : s.picks[i.first];
        store.waits = i.how == CAS ? s.picks[i.first] : 0;
        store.load_of = access;
        add(next, true, true, i.bytes, at, stored, store);
      }
      next.registers[i.into] = value;
      next.from[i.into] = 1u << access | through;
      next.picks[i.into] = 1u << access | load.picks;
      go(next);
    };
    guess(0, 0);
  }
};

const int MOST_EVENTS = 64;
int cat_change = 0;

// `source` is the store that a load takes, or -1, and `position` a store's place in its byte's order.
bool is_consistent(const vector<Event>& e, const vector<int>& source, const vector<int>& position) {
  int n = e.size();
  auto po = [&](int i, int j) { return e[i].thread == e[j].thread && e[i].line < e[j].line; };
  auto external = [&](int i, int j) { return e[i].thread != e[j].thread; };
  auto same_unit = [&](int i, int j) { return e[i].thread == e[j].thread && e[i].unit == e[j].unit; };
  auto coherence_after = [&](int i, int j) {  // ca: `j` overwrites what `i` made or took
    if (i == j || e[i].at != e[j].at || !e[j].is_store) return false;
    int mine = e[i].is_store ? position[i] : source[i] < 0 ? 0 : position[source[i]];
    return mine < position[j];
  };

  // Internal visibility, for each byte.
  for (int i = 0; i < n; i++)
    for (int j = 0; j < n; j++) {
      if (e[i].at != e[j].at || e[i].thread != e[j].thread) continue;
      bool is_rmw = e[j].load_of >= 0 && e[j].load_of == e[i].access;
      if ((po(i, j) || is_rmw) && !e[i].is_store && source[i] == j) return false;  // coRW
      if (po(i, j) && e[i].is_store && coherence_after(j, i)) return false;        // coWM
    }
  for (int store = 0; store < n; store++) {  // atomic
    if (e[store].load_of < 0) continue;
    for (int load = 0; load < n; load++)
      if (!external(load, store) && e[load].access == e[store].load_of && e[load].at == e[store].at)
        for (int other = 0; other < n; other++)
          if (external(other, store) && coherence_after(load, other) && coherence_after(other, store)) return false;
  }

  auto local_successor = [&](int store, int load) {  // lmrs
    if (!e[store].is_store || e[load].is_store || !po(store, load) || e[store].at != e[load].at) return false;
    for (int k = 0; k < n; k++)
      if (e[k].is_store && e[k].at == e[store].at && po(store, k) && po(k, load)) return false;
    return true;
  };
  auto depends = [&](unsigned loads, int thread, int load) {
    return !e[load].is_store && e[load].thread == thread && (loads >> e[load].access & 1);
  };
  vector<uint64_t> before(n, 0);  // lob, and then ob
  auto add = [&](int i, int j) { before[i] |= 1ull << j; };
  auto add_unit = [&](int i, int j) { for (int k = 0; k < n; k++) if (same_unit(k, j)) add(i, k); };
  auto close = [&] {
    for (int k = 0; k < n; k++)
      for (int i = 0; i < n; i++)
        if (before[i] >> k & 1) before[i] |= before[k];
  };
  for (int i = 0; i < n; i++)
    for (int j = 0; j < n; j++) {
      if (i == j || external(i, j)) continue;
      int t = e[i].thread;
      if (e[j].load_of >= 0 && e[j].load_of == e[i].access) add(i, j);               // rmw
      if (depends(e[j].address | e[j].data, t, i)) add(i, j);                        // addr | data
      if (e[j].is_store && depends(e[j].waits, t, i)) add(i, j);                     // ctrl; [W] | pob
      for (int k = 0; k < n; k++) {
        if (e[k].thread != t) continue;
        if (e[j].is_store && po(k, j) && depends(e[k].address_picks, t, i)) add(i, j);  // addr; [M]; po; [W]
        if (local_successor(k, j)) {
          if (depends(e[k].address | e[k].data, t, i)) add(i, j);                    // (addr | data); [M]; lmrs
          if (e[k].load_of >= 0 && e[k].load_of == e[i].access && !e[i].is_store
              && (e[j].acquires || e[j].acquires_pc)) add(i, j);                     // rmw; lmrs; [A | Q]
        }
      }
      if (!po(i, j)) continue;
      if (e[i].full < e[j].full) add(i, j);                                          // po; [dmb.full]; po
      if (!e[i].is_store && e[i].loads < e[j].loads) add(i, j);                      // [R]; po; [dmb.ld]; po
      if (e[i].is_store && e[j].is_store && e[i].stores < e[j].stores) add(i, j);    // [W]; ..[dmb.st]; po; [W]
      if (e[i].load_of >= 0) add(i, j);                                              // [A]; amo; [L]; po
      if (e[i].releases && e[j].acquires) add(i, j);                                 // [L]; po; [A]
      if (e[i].acquires || e[i].acquires_pc || e[j].releases) add(i, j);             // [A | Q]; po | po; [L]
      if (e[i].at == e[j].at && e[j].is_store) add_unit(i, j);                       // lmws; sca-class?
    }
  close();
  auto lob = before;
  for (int i = 0; i < n; i++)
    for (int j = 0; j < n; j++) {
      if (i == j) continue;
      if (external(i, j)) {                                                          // Exp-obs; sca-class?
        if (source[j] == i || coherence_after(i, j)) add_unit(i, j);
        continue;
      }
      for (int k = 0; k < n; k++) {
        if (e[k].thread != e[i].thread) continue;
        if (e[j].is_store && lob[k] >> j & 1 && depends(e[k].picks, e[i].thread, i)) add(i, j);  // pick-lob
        if (!e[i].is_store && !e[k].is_store && po(i, k) && e[i].at == e[k].at)      // Exp-haz-ob
          for (int l = 0; l < n; l++)
            if (same_unit(k, l) && !e[l].is_store)
              for (int m = 0; m < n; m++)
                if (external(l, m) && coherence_after(l, m)) add_unit(i, m);
      }
    }
  close();
  for (int i = 0; i < n; i++)
    if (before[i] >> i & 1) return false;  // external
  return true;
}

// ------------------------------------------------------------------------- all ends of a program

int most_paths = 20000, most_candidates = 1000000;  // of one program

struct Search {
  const Program& program;
  Ends by_axioms, by_promises;
  vector<Messages> tried;  // every order of the stores that some paths make
  bool is_too_large = false;
  int candidates = 0;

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
    Numbers memory(MEMORY, 0);
    for (auto& it : messages)
      for (int k = 0; k < it.write.bytes; k++) memory[it.write.at + k] = it.write.byte(it.write.at + k);
    combine(ends, 0, memory);
  }
  void axioms(const vector<Event>& events, const vector<const Path*>& paths) {
    int n = events.size();
    vector<vector<int>> stores(MEMORY);
    for (int i = 0; i < n; i++) if (events[i].is_store) stores[events[i].at].push_back(i);
    vector<int> source(n, -1), position(n, 0);
    function<void(int)> take = [&](int i) {
      if (is_too_large) return;
      while (i < n && events[i].is_store) i++;
      if (i < n) {
        const Event& it = events[i];
        source[i] = -1;
        if (it.value == 0) take(i + 1);
        for (int store : stores[it.at])
          if (events[store].value == it.value) { source[i] = store; take(i + 1); }
        source[i] = -1;
      } else if (++candidates > most_candidates) {
        is_too_large = true;
      } else if (is_consistent(events, source, position)) {
        Numbers whole;
        for (int a = 0; a < MEMORY; a++) whole.push_back(stores[a].empty() ? 0 : events[stores[a].back()].value);
        for (auto path : paths) whole.insert(whole.end(), path->end.begin(), path->end.end());
        by_axioms.insert(whole);
      }
    };
    function<void(int)> order = [&](int address) {
      if (is_too_large) return;
      if (address == MEMORY) return take(0);
      auto& those = stores[address];
      sort(those.begin(), those.end());
      do {
        bool keeps_program_order = true;  // else coWM fails
        for (size_t a = 0; a < those.size(); a++)
          for (size_t b = a + 1; b < those.size(); b++)
            keeps_program_order &= events[those[a]].thread != events[those[b]].thread || those[a] < those[b];
        if (!keeps_program_order) continue;
        for (size_t k = 0; k < those.size(); k++) position[those[k]] = k + 1;
        order(address + 1);
      } while (next_permutation(those.begin(), those.end()));
    };
    order(0);
  }
  vector<vector<Path>> paths() {
    size_t n = program.threads.size();
    vector<set<Number>> values(MEMORY, {0});
    for (;;) {
      vector<vector<Path>> all(n);
      auto more = values;
      for (size_t t = 0; t < n; t++) {
        Paths::State first;
        first.registers = Numbers(program.registers[t], program.registers[t] + REGISTERS);
        first.from = first.picks = vector<unsigned>(REGISTERS, 0);
        Paths{program.threads[t], (int)t, values, all[t]}.go(first);
        for (auto& path : all[t])
          for (auto& it : path.events) if (it.is_store) more[it.at].insert(it.value);
        if (all[t].size() > MOST_PATHS) { is_too_large = true; return all; }
      }
      if (more == values) return all;
      values = more;
    }
  }
  void run(bool with_axioms, bool with_promises) {
    size_t n = program.threads.size();
    auto all = paths();
    double product = 1;
    for (auto& those : all) product *= those.size();
    if (is_too_large || product > most_paths) { is_too_large = true; return; }
    set<Messages> seen;
    vector<const Path*> chosen(n);
    function<void(size_t)> choose = [&](size_t t) {
      if (is_too_large) return;
      if (t < n) {
        for (auto& path : all[t]) { chosen[t] = &path; choose(t + 1); }
        return;
      }
      vector<Event> events;
      for (auto path : chosen) events.insert(events.end(), path->events.begin(), path->events.end());
      if (events.size() > MOST_EVENTS) { is_too_large = true; return; }
      for (auto& load : events) {
        bool is_there = load.is_store || load.value == 0;
        for (auto& store : events) is_there |= store.is_store && store.at == load.at && store.value == load.value;
        if (!is_there) return;
      }
      if (with_axioms) axioms(events, chosen);
      if (!with_promises) return;
      Messages messages;
      for (size_t t = 0; t < n; t++) for (auto& it : chosen[t]->writes) messages.push_back({(int)t, it});
      if (messages.size() > 8) { is_too_large = true; return; }
      sort(messages.begin(), messages.end());
      do if (seen.insert(messages).second) { tried.push_back(messages); promises(messages); }
      while (next_permutation(messages.begin(), messages.end()));
    };
    choose(0);
  }
};

// ------------------------------------------------------------------------------------ Buffers.antt

// Weaker or other premises, which must let some program through that shows more on Arm.
int no_stores_alone = 0, no_unseen = 0, no_loads_alone = 0, failing_exchange_drains = 0, in_order = 0;

struct Buffers {
  struct Store { int8_t at, bytes, is_unordered, unused[5]; Number value; };
  struct Thread { int32_t pc, count; Number registers[REGISTERS]; Store buffer[8]; };
  struct State { uint8_t ram[MEMORY]; Thread threads[MOST_THREADS]; };
  const Program& program;
  bool races = false, is_too_large = false;
  Ends ends;
  unordered_set<string> seen;

  static bool covers(const Store& it, int address) { return it.at <= address && address < it.at + it.bytes; }
  static void land(uint8_t* ram, const Store& it) {
    for (int k = 0; k < it.bytes; k++) ram[it.at + k] = byte_of(it.value, k);
  }
  const Instruction* next_of(const State& now, int t) const {
    int pc = now.threads[t].pc;
    return pc < (int)program.threads[t].size() ? &program.threads[t][pc] : nullptr;
  }
  static bool loads_from(const Instruction* i, const Thread& it, int address) {
    if (!i || (i->kind != LOAD && i->kind != UPDATE)) return false;
    int at = it.registers[i->base] + i->offset;
    return at <= address && address < at + i->bytes;
  }
  void check(const State& now) {
    int n = program.threads.size();
    for (int t = 0; t < n; t++)
      for (int k = 0; k < now.threads[t].count; k++) {
        const Store& it = now.threads[t].buffer[k];
        if (!it.is_unordered) continue;
        for (int address = it.at; address < it.at + it.bytes; address++)
          for (int other = 0; other < n; other++) {
            if (other == t) continue;
            const Thread& theirs = now.threads[other];
            for (int m = 0; m < theirs.count; m++)
              races |= covers(theirs.buffer[m], address) && !no_stores_alone;
            races |= loads_from(next_of(now, other), theirs, address) && !no_unseen;
          }
      }
  }
  // The thread `t` takes this step.
  void step(const State& now, int t, const State& next) {
    for (int other = 0; other < (int)program.threads.size() && !no_loads_alone; other++) {
      const Instruction* i = next_of(now, other);
      if (other == t || !i || i->kind != LOAD || i->how != PLAIN) continue;
      for (int address = 0; address < MEMORY; address++)
        races |= now.ram[address] != next.ram[address] && loads_from(i, now.threads[other], address);
    }
    go(next);
  }
  void go(const State now) {
    if (is_too_large || races) return;
    if (!seen.insert(string((const char*)&now, sizeof now)).second) return;
    if (seen.size() > 200000) { is_too_large = true; return; }
    check(now);
    bool is_end = true;
    for (int t = 0; t < (int)program.threads.size(); t++) {
      const Thread& it = now.threads[t];
      if (next_of(now, t)) { is_end = false; execute(now, t); }
      for (int k = 0; k < it.count; k++) {
        is_end = false;
        bool may = k == 0 || (it.buffer[k].is_unordered && !in_order);
        for (int older = 0; older < k; older++)
          for (int a = 0; a < it.buffer[k].bytes; a++) may &= !covers(it.buffer[older], it.buffer[k].at + a);
        if (!may) continue;
        State next = now;
        Thread& own = next.threads[t];
        for (int m = k; m + 1 < it.count; m++) own.buffer[m] = it.buffer[m + 1];
        own.buffer[--own.count] = {};
        land(next.ram, it.buffer[k]);
        step(now, t, next);
      }
    }
    if (!is_end) return;
    Numbers end(now.ram, now.ram + MEMORY);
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
    int at = it.registers[i.base] + i.offset;
    if (i.kind <= UPDATE && (at < 0 || at + i.bytes > MEMORY)) { is_too_large = true; return; }
    if (i.kind == LOAD || i.kind == UPDATE) {
      Number found = 0;
      for (int k = 0; k < i.bytes; k++) {
        Number byte = now.ram[at + k];
        for (int m = 0; m < it.count; m++)
          if (covers(it.buffer[m], at + k)) byte = byte_of(it.buffer[m].value, at + k - it.buffer[m].at);
        found |= byte << 8 * k;
      }
      own.registers[i.into] = found;
      if (i.kind == UPDATE) {
        Number value;
        bool stores = updates(i, found, it.registers, value);
        if ((stores || failing_exchange_drains) && it.count) return;
        if (stores) land(next.ram, {(int8_t)at, (int8_t)i.bytes, 0, {}, value});
      }
    } else if (i.kind == STORE) {
      for (auto& part : parts(is_whole(i, at), {at, i.bytes, low(it.registers[i.first], i.bytes)})) {
        if (own.count == 8) { is_too_large = true; return; }
        own.buffer[own.count++] = {(int8_t)part.at, (int8_t)part.bytes, i.how == PLAIN, {}, part.value};
      }
    } else if (i.kind == FENCE) {
      if (i.how == FULL && it.count) return;
    } else if (i.kind == CHOOSE) {
      own.registers[i.into] = it.registers[it.registers[i.first] ? i.second : i.base];
    } else if (i.kind == COMPUTE) {
      own.registers[i.into] = computed(i.f, it.registers[i.first], it.registers[i.second]);
    } else if (it.registers[i.first]) {
      own.pc = i.target;
    }
    step(now, t, next);
  }
  void run() {
    State first;
    memset(&first, 0, sizeof first);
    for (size_t t = 0; t < program.threads.size(); t++)
      copy_n(program.registers[t], REGISTERS, first.threads[t].registers);
    go(first);
  }
};

// --------------------------------------------------------------------------------- random programs

mt19937_64 source_of_chance;
int below(int n) { return source_of_chance() % n; }
bool in_hundred(int n) { return below(100) < n; }

int threads = 2, accesses = 5, most = 4;    // threads, accesses in all, accesses of a thread
int guarded = 40, loaded = 30, waits = 1;   // chances of a branch before an access and of a loaded
                                            // register as value or for the address; whether exchanges wait
int fenced = 15, misaligned = 15, paired = 10, words = 4;  // chances; bytes of memory in use
int chosen = 0;                             // chance of a CSEL that a loaded register decides
int sizes[] = {3, 4, 2, 0};                 // how often 1, 2, 4 and 8 bytes
int weights[] = {5, 2, 1, 5, 2, 2, 1, 1};   // ldr ldar ldapr str stlr casal swpal ldaddal

template <int N> int pick(int (&from)[N]) {
  int total = 0, k = 0;
  for (int w : from) total += w;
  for (int it = below(total); it >= from[k];) it -= from[k++];
  return k;
}

// Register 0 is 0, 1 to 3 hold constants with two different bytes and are never changed.
void set_constants(Program& program, int t) {
  const Number constants[] = {0, 0x0101010101010101, 0x0202020202020202, 0x0201020102010201};
  for (int k = 0; k < 4; k++) program.registers[t][k] = low(constants[k], sizes[3] ? 8 : 4);
}

// Some accesses are skipped by a branch on what was loaded, alone or with all that follows.
Program random_program() {
  Program program;
  program.threads.resize(threads);
  int left = accesses;
  memset(program.registers, 0, sizeof program.registers);
  for (int t = 0; t < threads; t++) {
    set_constants(program, t);
    Code& code = program.threads[t];
    vector<int> from_memory, to_end;
    int fresh = 4;
    auto some = [&] { return from_memory[below(from_memory.size())]; };
    auto use_loaded = [&](int chance) { return !from_memory.empty() && in_hundred(chance); };
    auto compute = [&](int f, int first, int second) {
      Instruction it;
      it.kind = COMPUTE; it.into = fresh; it.f = f; it.first = first; it.second = second;
      code.push_back(it);
      return fresh++;
    };
    auto branch = [&](int test, int target) {
      Instruction it;
      it.kind = CBNZ; it.first = test; it.target = target;
      code.push_back(it);
    };
    int most_new = chosen ? 5 : 4;  // registers that one round of this loop may set
    for (int count = 1 + below(most); count > 0 && left > 0 && fresh + most_new < REGISTERS; count--, left--) {
      Instruction it;
      int which = pick(weights);
      it.kind = which < 3 ? LOAD : which < 5 ? STORE : UPDATE;
      it.how = which < 3 ? which : which < 5 ? which - 3 : which - 5;
      it.bytes = min(1 << pick(sizes), words);
      it.offset = it.bytes * below(words / it.bytes);
      if (it.how == PLAIN && it.kind != UPDATE && it.bytes > 1 && it.bytes < words && in_hundred(misaligned))
        it.offset = below(words - it.bytes + 1);
      if (in_hundred(fenced)) {
        Instruction fence;
        fence.kind = FENCE; fence.how = below(3);
        code.push_back(fence);
      }
      if (chosen && use_loaded(chosen)) {
        Instruction choice;
        choice.kind = CHOOSE; choice.first = some(); choice.into = fresh;
        choice.second = use_loaded(40) ? some() : below(4);
        choice.base = use_loaded(40) ? some() : below(4);
        code.push_back(choice);
        from_memory.push_back(fresh++);
      }
      int guard = -1;
      if (use_loaded(guarded)) {
        int test = some();
        if (below(2)) branch(test, code.size() + 2), test = 1;
        guard = code.size();
        branch(test, 0);
      }
      if (use_loaded(loaded / 3)) it.base = compute(4, some(), 0);
      int value = use_loaded(loaded) ? some() : 1 + below(3);
      if (it.kind == LOAD) {
        it.into = fresh++;
        from_memory.push_back(it.into);
      } else if (it.kind == STORE) {
        it.first = value;
      } else if (it.how == CAS) {
        it.first = !from_memory.empty() && below(2) ? some() : fresh++;
        it.second = value;
        it.into = it.first;
        if (waits) it.base = compute(6, it.base, it.first);  // the address depends on the compare register
        from_memory.push_back(it.into);
      } else {
        it.first = value;
        it.into = fresh++;
        from_memory.push_back(it.into);
      }
      code.push_back(it);
      if (it.how == PLAIN && it.kind != UPDATE && it.offset + 2 * it.bytes <= words && left > 1 && in_hundred(paired)) {
        it.joined = true;
        it.offset += it.bytes;
        if (it.kind == LOAD) from_memory.push_back(it.into = fresh++);
        else it.first = use_loaded(loaded) ? some() : 1 + below(3);
        code.push_back(it);
        left--;
      }
      if (guard < 0) continue;
      if (below(3)) code[guard].target = code.size();
      else to_end.push_back(guard);
    }
    for (int guard : to_end) code[guard].target = code.size();
  }
  return program;
}

// ---------------------------------------------------------------------- programs of a certain shape

// All programs of a shape in some list of shapes, with each combination of sizes, places and kinds: `turn`
// counts through them.
struct Turn {
  uint64_t rest;
  int choose(int n) { int it = rest % n; rest /= n; return it; }
};

int shape = 0;

// Two threads with two accesses each, in the four shapes of two stores, two loads and mixtures. Each access has
// a size, a place and a kind, and the second may depend on the first by its data, its address or a branch, or a
// barrier may stand between them. Drawn at random, since there are too many.
Program shaped_program() {
  Program program;
  memset(program.registers, 0, sizeof program.registers);
  int kinds[][2] = {{0, 0}, {0, 1}, {1, 0}, {1, 1}};
  int count = shape ? shape : 2;
  for (int t = 0; t < count; t++) {
    set_constants(program, t);
    Code code;
    int fresh = 4, loaded_into = -1;
    auto kind = kinds[below(4)];
    int accesses_here = 2 + (count == 2 && below(3) == 0);
    for (int k = 0; k < accesses_here; k++) {
      Instruction it;
      bool stores = k < 2 ? kind[k] : below(2);
      int update = below(6);
      it.kind = update == 0 ? UPDATE : stores ? STORE : LOAD;
      int with_eight = sizes[3] > 0;
      it.bytes = 1 << (with_eight + below(3));
      it.how = it.kind == UPDATE ? below(3) : in_hundred(60) ? PLAIN : 1 + (it.kind == LOAD ? below(2) : 0);
      it.offset = it.bytes * below((4 << with_eight) / it.bytes);
      if (it.bytes == 2 && it.how == PLAIN && it.kind != UPDATE && in_hundred(misaligned)) it.offset = 1;
      if (k > 0) {
        Instruction between;
        if (chosen && loaded_into >= 0 && in_hundred(chosen)) {
          between.kind = CHOOSE; between.into = fresh; between.first = loaded_into;
          between.second = below(4); between.base = below(4);
          code.push_back(between);
          loaded_into = fresh++;
          between = Instruction();
        }
        int link = below(6);
        if (link == 1) {
          between.kind = FENCE; between.how = below(3);
          code.push_back(between);
        }
        if (loaded_into >= 0 && link == 2) {
          between.kind = COMPUTE; between.into = fresh; between.f = 4; between.first = loaded_into;
          code.push_back(between);
          it.base = fresh++;
        }
        if (loaded_into >= 0 && link == 3) {
          between.kind = CBNZ; between.first = loaded_into; between.target = code.size() + 1;
          code.push_back(between);  // to the next instruction: only the dependency counts
        }
        if (loaded_into >= 0 && link >= 4) it.first = loaded_into;
      }
      if (it.kind != LOAD && it.first == 0) it.first = 1 + below(3);
      if (it.kind == UPDATE && it.how == CAS) {
        it.second = 1 + below(3);
        if (it.first < 4 && below(2)) it.first = 0;
        // A CAS writes what it found to its compare register, so constants are copied first.
        Instruction copy;
        copy.kind = COMPUTE; copy.into = fresh; copy.f = 0; copy.first = it.first;
        code.push_back(copy);
        it.first = it.into = fresh++;
        if (waits) {
          copy.into = fresh; copy.f = 6; copy.first = it.base; copy.second = it.first;
          code.push_back(copy);
          it.base = fresh++;
        }
      } else {
        it.into = fresh++;
      }
      code.push_back(it);
      if (it.kind != STORE) loaded_into = it.into;
    }
    program.threads.push_back(code);
  }
  return program;
}

// A thread loads, a CSEL chooses by that what it stores, it loads its own store, and stores again. The other
// thread answers the last store by a store to the first place, after a barrier or by its data. That is where a
// dependency through a choice and through the thread's own store shows.
Program chained_program() {
  Program program;
  memset(program.registers, 0, sizeof program.registers);
  for (int t = 0; t < 2; t++) set_constants(program, t);
  Code first, second;
  auto access = [&](Code& code, Kind kind, int how, int place, int reg) {
    Instruction it;
    it.kind = kind; it.how = how; it.bytes = 1; it.offset = place;
    if (kind == LOAD) it.into = reg; else it.first = reg;
    code.push_back(it);
  };
  auto choose = [&](int into, int by) {
    Instruction it;
    it.kind = CHOOSE; it.into = into; it.first = by; it.second = 1 + below(3); it.base = below(4);
    first.push_back(it);
  };
  access(first, LOAD, below(3), 0, 4);
  choose(5, 4);
  access(first, STORE, in_hundred(15), 1, 5);
  access(first, LOAD, below(3), 1, 6);
  int link = below(4), last = 1;
  if (link == 1) last = 6;
  if (link == 2) choose(7, 6), last = 7;
  if (link == 3) access(first, LOAD, below(3), 3, 7);
  access(first, STORE, 0, 2, last);
  access(second, LOAD, below(3), 2, 4);
  int answer = below(3);
  if (answer == 0) {
    Instruction fence;
    fence.kind = FENCE; fence.how = below(2);
    second.push_back(fence);
  }
  access(second, STORE, answer == 2, 0, answer == 1 ? 4 : 1);
  program.threads = {first, second};
  return program;
}

// ------------------------------------------------------------------------------------------- main

// With `change=K` only the cases in which that change shows, each with the ends without the change.
int tell_apart = 0, written_cases = 0, most_cases = 1000000000;

void write_case(const Program& program, const Messages& messages, int id) {
  Ends ends;
  Promising{program, messages, id, ends}.run();
  if (tell_apart) {
    Ends others;
    change = tell_apart;
    Promising{program, messages, id, others}.run();
    change = 0;
    if (ends == others) return;
  } else if (ends.empty() && below(4)) return;
  written_cases++;
  printf("%d |", id);
  for (Number it : program.registers[id]) printf(" %" PRIu64, it);
  printf(" |");
  for (auto& it : messages) printf(" %d,%d,%d,%" PRIu64, it.by, it.write.at, it.write.bytes, it.write.value);
  printf(" |");
  for (auto& i : program.threads[id])
    printf(" %d,%d,%d,%d,%d,%d,%d,%d,%d,%d", i.kind, i.how, i.into, i.bytes, i.base, i.offset, i.first, i.second,
           i.f, i.target);
  printf(" |");
  for (auto& end : ends)
    for (size_t k = 0; k < end.size(); k++) printf("%s%" PRIu64, k ? "," : " ", end[k]);
  puts("");
}

// The program for herd7. Memory is one word `x` of 8 bytes. Returns false if a thread needs what a litmus test
// can't say.
bool write_litmus(const Program& program, const string& folder, int number, const Ends& ends) {
  string name = "B" + to_string(number);
  FILE* out = fopen((folder + "/" + name + ".litmus").c_str(), "w");
  if (!out) return false;
  auto refuse = [&] { fclose(out); remove((folder + "/" + name + ".litmus").c_str()); return false; };
  // All registers that some instruction loads. herd7 shows only 32 bits of one without a type.
  vector<pair<int, int>> shown;
  for (size_t t = 0; t < program.threads.size(); t++) {
    set<int> those;
    for (auto& i : program.threads[t]) if (i.kind == LOAD || i.kind == UPDATE) those.insert(i.into);
    for (int r : those) shown.push_back({(int)t, r});
  }
  fprintf(out, "AArch64 %s\n{ uint64_t x = 0;", name.c_str());
  for (auto& it : shown) fprintf(out, " uint64_t %d:X%d;", it.first, it.second);
  fprintf(out, "\n");
  for (size_t t = 0; t < program.threads.size(); t++) {
    fprintf(out, "%zu:X20=x;", t);
    for (int r = 1; r < 4; r++) fprintf(out, " %zu:X%d=%" PRIu64 ";", t, r, program.registers[t][r]);
    fprintf(out, "\n");
  }
  fprintf(out, "}\n");
  vector<vector<string>> lines(program.threads.size());
  size_t longest = 0;
  for (size_t t = 0; t < program.threads.size(); t++) {
    auto& code = program.threads[t];
    set<int> targets;
    for (auto& i : code) if (i.kind == CBNZ) targets.insert(i.target);
    auto& to = lines[t];
    char text[200];
    // Register 0 holds 0. Addresses are X20 + base + offset, computed into X21, X22 and so on.
    int scratch = 21;
    for (int pc = 0; pc <= (int)code.size(); pc++) {
      if (targets.count(pc)) to.push_back("L" + to_string(t) + to_string(pc) + ":");
      if (pc == (int)code.size()) break;
      auto& i = code[pc];
      auto line = [&](const char* format, auto... rest) {
        snprintf(text, sizeof text, format, rest...);
        to.push_back(text);
      };
      const char* size = i.bytes == 1 ? "B" : i.bytes == 2 ? "H" : "";
      char data = i.bytes == 8 ? 'X' : 'W', all = sizes[3] ? 'X' : 'W';
      int address = 20;
      if (i.kind <= UPDATE) {
        bool is_pair = pc + 1 < (int)code.size() && code[pc + 1].joined;
        if (i.joined) continue;
        if (is_pair && i.bytes < 4) return refuse();
        bool is_simple = i.kind != UPDATE && i.how == PLAIN && i.base == 0 && !is_pair
            && i.offset % i.bytes == 0;
        if (!is_simple) {
          address = scratch++;
          if (scratch > 30) return refuse();
          line("ADD X%d,X20,W%d,UXTW", address, i.base);
          if (i.offset) line("ADD X%d,X%d,#%d", address, address, i.offset);
        }
        int offset = is_simple ? i.offset : 0;
        if (is_pair) {
          auto& other = code[pc + 1];
          if (i.kind == LOAD) line("LDP W%d,W%d,[X%d]", i.into, other.into, address);
          else line("STP W%d,W%d,[X%d]", i.first, other.first, address);
        } else if (i.kind == LOAD) {
          const char* names[] = {"LDR", "LDAR", "LDAPR"};
          if (offset) line("%s%s %c%d,[X%d,#%d]", names[i.how], size, data, i.into, address, offset);
          else line("%s%s %c%d,[X%d]", names[i.how], size, data, i.into, address);
        } else if (i.kind == STORE) {
          const char* names[] = {"STR", "STLR"};
          if (offset) line("%s%s %c%d,[X%d,#%d]", names[i.how], size, data, i.first, address, offset);
          else line("%s%s %c%d,[X%d]", names[i.how], size, data, i.first, address);
        } else if (i.how == CAS) {
          line("CASAL%s %c%d,%c%d,[X%d]", size, data, i.first, data, i.second, address);
        } else {
          line("%s%s %c%d,%c%d,[X%d]", i.how == SWP ? "SWPAL" : "LDADDAL", size, data, i.first, data, i.into,
               address);
        }
      } else if (i.kind == FENCE) {
        const char* names[] = {"DMB ISH", "DMB ISHLD", "DMB ISHST"};
        line("%s", names[i.how]);
      } else if (i.kind == CBNZ) {
        line("CBNZ %c%d,L%zu%d", all, i.first, t, i.target);
      } else if (i.kind == CHOOSE) {
        line("CMP %c%d,#0", all, i.first);
        line("CSEL %c%d,%c%d,%c%d,NE", all, i.into, all, i.second, all, i.base);
      } else if (i.f == 0) {
        line("MOV %c%d,%c%d", all, i.into, all, i.first);
      } else if (i.f == 4) {
        line("EOR %c%d,%c%d,%c%d", all, i.into, all, i.first, all, i.first);
        if (i.second) return refuse();
      } else if (i.f == 6) {
        line("EOR %c19,%c%d,%c%d", all, all, i.second, all, i.second);
        line("ADD %c%d,%c%d,%c19", all, i.into, all, i.first, all);
      } else {
        return refuse();
      }
    }
    longest = max(longest, to.size());
  }
  for (size_t t = 0; t < lines.size(); t++) fprintf(out, " P%-24zu%s", t, t + 1 < lines.size() ? "|" : ";\n");
  for (size_t k = 0; k < longest; k++)
    for (size_t t = 0; t < lines.size(); t++)
      fprintf(out, " %-25s%s", k < lines[t].size() ? lines[t][k].c_str() : "", t + 1 < lines.size() ? "|" : ";\n");
  fprintf(out, "locations [x;");
  for (auto& it : shown) fprintf(out, "%d:X%d;", it.first, it.second);
  fprintf(out, "]\nexists (true)\n");
  fclose(out);
  FILE* expected = fopen((folder + "/" + name + ".ends").c_str(), "w");
  set<string> all;
  for (auto& end : ends) {
    uint64_t memory = 0;
    for (int a = 0; a < MEMORY; a++) memory |= (uint64_t)end[a] << 8 * a;
    string text;
    for (auto& it : shown)
      text += to_string(it.first) + ":X" + to_string(it.second) + "="
          + to_string(end[MEMORY + it.first * (REGISTERS + 1) + it.second]) + "; ";
    all.insert(text + "[x]=" + to_string(memory) + ";");
  }
  for (auto& it : all) fprintf(expected, "%s\n", it.c_str());
  fclose(expected);
  return true;
}

// Programs come as `name | registers | code | registers | code ...`, one register file and one code for each
// thread. An instruction is the numbers of its fields, in their order.
Program read_program(const string& line, string& name) {
  stringstream parts_of(line);
  string text;
  getline(parts_of, name, '|');
  Program program = {};
  for (int t = 0; getline(parts_of, text, '|'); t++) {
    stringstream registers(text);
    for (Number& it : program.registers[t]) registers >> it;
    getline(parts_of, text, '|');
    stringstream code(text);
    Code all;
    for (Instruction i; code >> i.kind >> i.how >> i.into >> i.bytes >> i.base >> i.offset >> i.first >> i.second
                        >> i.f >> i.target >> i.joined;)
      all.push_back(i);
    program.threads.push_back(all);
  }
  return program;
}
void write_ends(const Ends& ends) {
  for (auto& end : ends)
    for (size_t k = 0; k < end.size(); k++) printf("%s%" PRIu64, k ? "," : " ", end[k]);
}
void answer(const string& line) {
  string name;
  Program program = read_program(line, name);
  Search arm{program, {}, {}, {}};
  arm.run(true, false);
  printf("%s|", name.c_str());
  if (arm.is_too_large) printf(" too large");
  else write_ends(arm.by_axioms);
  puts("");
}

// The same with more: after the ends by Axioms, whether those by Promising are the same, and then some memories
// with the ends of each thread by Promising without the rules that `hazard` and `picks` add. Each is
// `; thread ; messages ; ends`.
int memories = 2;
void answer_more(const string& line) {
  string name;
  Program program = read_program(line, name);
  Search arm{program, {}, {}, {}};
  hazard = picks = 1;
  arm.run(true, true);
  printf("%s|", name.c_str());
  if (arm.is_too_large) { puts(" too large"); return; }
  write_ends(arm.by_axioms);
  printf("| %s |", arm.by_axioms == arm.by_promises ? "same" : "different");
  hazard = picks = 0;
  for (int n = 0; n < memories && !arm.tried.empty(); n++) {
    const Messages& messages = arm.tried[below(arm.tried.size())];
    for (int t = 0; t < (int)program.threads.size(); t++) {
      Ends ends;
      Promising{program, messages, t, ends}.run();
      if (ends.empty() && below(4)) continue;
      printf(" ; %d ;", t);
      for (auto& it : messages) printf(" %d,%d,%d,%" PRIu64, it.by, it.write.at, it.write.bytes, it.write.value);
      printf(" ;");
      write_ends(ends);
    }
  }
  puts("");
}

void show_only(const char* what, const Ends& these, const Ends& those) {
  for (auto& end : these) {
    if (those.count(end)) continue;
    printf("  %s: memory", what);
    for (int a = 0; a < MEMORY; a++) printf(" %" PRIx64, end[a]);
    for (size_t k = MEMORY; k < end.size(); k += REGISTERS + 1) {
      printf(" |");
      for (int r = 4; r < REGISTERS; r++) if (end[k + r]) printf(" r%d=%" PRIx64, r, end[k + r]);
    }
    puts("");
  }
}

int main(int count, char** arguments) {
  string mode = count > 1 ? arguments[1] : "", folder;
  int programs = 1000, seed = 1, shaped = 0;
  map<string, int*> names = {
      {"programs", &programs}, {"seed", &seed}, {"threads", &threads}, {"accesses", &accesses},
      {"most", &most}, {"guarded", &guarded}, {"loaded", &loaded}, {"waits", &waits}, {"fenced", &fenced},
      {"misaligned", &misaligned}, {"paired", &paired}, {"words", &words}, {"shaped", &shaped}, {"shape", &shape},
      {"chosen", &chosen}, {"picks", &picks}, {"memories", &memories},
      {"one", sizes}, {"two", sizes + 1}, {"four", sizes + 2}, {"eight", sizes + 3},
      {"most_paths", &most_paths}, {"most_candidates", &most_candidates}, {"change", &change}, {"most_cases", &most_cases}, {"hazard", &hazard}, {"lse2", &lse2}, {"ldr", weights}, {"ldar", weights + 1}, {"ldapr", weights + 2}, {"str", weights + 3},
      {"stlr", weights + 4}, {"casal", weights + 5}, {"swpal", weights + 6}, {"ldaddal", weights + 7},
      {"no_stores_alone", &no_stores_alone}, {"no_unseen", &no_unseen}, {"no_loads_alone", &no_loads_alone},
      {"failing_exchange_drains", &failing_exchange_drains}, {"in_order", &in_order}};
  bool is_known = mode == "axioms" || mode == "theorem" || mode == "cases" || mode == "litmus"
      || mode == "read" || mode == "threads";
  for (int k = 2; k < count; k++) {
    string it = arguments[k];
    size_t equal = it.find('=');
    if (mode == "litmus" && equal == string::npos) { folder = it; continue; }
    is_known &= equal != string::npos && names.count(it.substr(0, equal));
    if (is_known) *names[it.substr(0, equal)] = atoi(it.c_str() + equal + 1);
  }
  if (!is_known || threads > MOST_THREADS || words > MEMORY) {
    puts("usage: bytes axioms|theorem|cases|litmus|read|threads [name=value ...], with at most 4 threads");
    return 2;
  }
  source_of_chance.seed(seed);
  if (mode == "read" || mode == "threads") {
    char* line = nullptr;
    size_t size = 0;
    while (getline(&line, &size, stdin) > 0) mode == "read" ? answer(line) : answer_more(line), fflush(stdout);
    free(line);
    return 0;
  }
  if (mode == "cases") tell_apart = change, change = 0;
  int met = 0, several = 0, wrong = 0, large = 0;
  for (int k = 0; k < programs; k++) {
    Program program = shaped == 2 ? chained_program() : shaped ? shaped_program() : random_program();
    Search arm{program, {}, {}, {}};
    if (mode == "cases") {
      if (written_cases >= most_cases) break;
      arm.run(false, true);
      for (int n = 0; n < 2 && !arm.tried.empty() && !arm.is_too_large; n++) {
        const Messages& messages = arm.tried[below(arm.tried.size())];
        for (int t = 0; t < (int)program.threads.size(); t++) write_case(program, messages, t);
      }
      continue;
    }
    Buffers buffers{program};
    if (mode == "theorem") {
      buffers.run();
      if (buffers.races) continue;
      if (buffers.is_too_large) { large++; continue; }
    }
    arm.run(true, mode == "axioms");
    if (arm.is_too_large) { large++; continue; }
    if (mode == "litmus") { met += write_litmus(program, folder, k, arm.by_axioms); continue; }
    met++;
    several += arm.by_axioms.size() > 1;
    bool good = mode == "axioms"
        ? (hazard && picks && !lse2 ? arm.by_axioms == arm.by_promises
           : includes(arm.by_promises.begin(), arm.by_promises.end(), arm.by_axioms.begin(), arm.by_axioms.end()))
        : includes(buffers.ends.begin(), buffers.ends.end(), arm.by_axioms.begin(), arm.by_axioms.end());
    if (!good && wrong++ == 0) {
      print(program);
      if (mode == "axioms") {
        show_only("only by promises", arm.by_promises, arm.by_axioms);
        show_only("only by the axioms", arm.by_axioms, arm.by_promises);
      } else {
        show_only("only on Arm", arm.by_axioms, buffers.ends);
      }
    }
  }
  if (mode == "cases") return 0;
  printf("%s: %d programs, too large %d, compared %d, with several ends %d, wrong %d\n", mode.c_str(), programs,
         large, met, several, wrong);
  return wrong ? 1 : 0;
}
