"""Lossless early-game projection of ReplayEngine onto Prm and local flags.

Each row is [destination, choice (-1 for automatic), requires, effects, stops, gate mask].
A file jump ends a segment. This shares the entire continuation, including
the overnight reset, across all callers. Stops are dialogue ranges at a given
effect prefix, so a save after a menu never borrows its pre-menu state.
"""
from __future__ import annotations

from collections import defaultdict
from graphlib import TopologicalSorter
from struct import unpack_from

from early_rules import GATE_FIELDS, scan_early_references
from state_replay import ENTRY, ReplayError, _i32
from stsc import A2, COMPARE, LOCAL, PRM, SYSTEM, TEMP, U32

SCOPE_PREFIXES = ("1st/start", "1st/day01_", "1st/day02_", "1st/day03_")
# [7] is mirrored in local [18] until the investigation overwrites it.
# [8] is an unknown historical input, never the current global value.
SYSTEM_INPUTS = (0, 6, 7, 8, 9, 10)
INTERESTING = {1, 6, 7, 13, 15, 18, 21, 22, 23, 26, 27, 29, 30,
               0x50, 0x54, 0x5A, 0x78, 0x79, 0x8E}


def _expr(op, a, b):
    if not isinstance(a, tuple) and not isinstance(b, tuple):
        if op == "&&":
            return bool(a and b)
        if op == "||":
            return bool(a or b)
        return COMPARE[op](a, b)
    if op == "&&":
        if a is False or b is False:
            return False
        if a is True or b is True:
            return b if a is True else a
    if op == "||":
        if a is True or b is True:
            return True
        if a is False or b is False:
            return b if a is False else a
    return (op, a, b)


def _value(expr, state):
    if isinstance(expr, (int, bool)):
        return expr
    op = expr[0]
    if op == "r":
        return state[expr[1]]
    if op == "!":
        return not _value(expr[1], state)
    a, b = _value(expr[1], state), _value(expr[2], state)
    return _i32(a + b) if op == "+" else _expr(op, a, b)


def _apply(state, ops):
    result = list(state)
    for op, i, v in ops:
        if op == "+":
            result[i] = _i32(result[i] + v)
        elif op == "c":
            result[i] = result[v]
        else:
            result[i] = v
    return tuple(result)


class Compiler:
    def __init__(self, engine, pf, ff):
        self.vm = engine
        self.refs = ([PRM | i for i in pf] + [LOCAL | i for i in ff]
                     + [SYSTEM | i for i in SYSTEM_INPUTS])
        self.pos = {ref: i for i, ref in enumerate(self.refs)}
        self.tables = {}
        self.unsupported = []
        self.edges = defaultdict(list)
        self.sides = {}
        self.menus = {}
        self.choice_pcs = {}
        self.pages = {}
        self.repeats = {}
        self.endings = {}
        self.pc = ENTRY

    def table(self, s):
        if s in self.tables:
            return self.tables[s]
        data = self.vm.script_data(s)
        block = data["block"]
        # Canonical continuations. A condition may be removed only when *both*
        # continuations are the very same program point. No exit-set heuristic.
        skip = {}
        for pc, op, _ in reversed(data["seq"]):
            nxt = data["by_pc"][pc][2]
            if op == 6:
                dest = U32.unpack_from(block, pc + 1)[0]
                skip[pc] = skip.get(dest, dest)
            elif op == 0x1A:
                dest = U32.unpack_from(block, pc + 1)[0]
                pure = dest in skip and block[skip[dest]] in (0x07, 0x1B)
                skip[pc] = skip.get(nxt, nxt) if pure else pc
            elif op == 0x12:
                # Discard achievement writes only. A surviving read of a
                # discarded field raises in read(), so projection fails closed.
                ref = U32.unpack_from(block, pc + 1)[0]
                dead = (ref & 0xFFFF0000) == SYSTEM and ref not in self.pos
                skip[pc] = skip.get(nxt, nxt) if dead else pc
            elif op not in INTERESTING:
                skip[pc] = skip.get(nxt, nxt)
            elif op == 0x1D:
                _, alt = self.vm.if_tree(s, pc)
                a, b = skip.get(nxt, nxt), skip.get(alt, alt)
                skip[pc] = a if a == b else pc
            else:
                skip[pc] = pc
        # A backwards Goto can point at a display instruction whose
        # continuation was not known during the reverse pass.
        for pc, target in skip.items():
            seen = set()
            while target != skip.get(target, target):
                if target in seen:
                    raise ValueError(f"无进展的跳转 {s}@{target:#x}")
                seen.add(target)
                target = skip[target]
            skip[pc] = target
        self.tables[s] = block, data["by_pc"], skip
        return self.tables[s]

    def read(self, ref, env):
        if ref < 0x80000000 or ref >= 0xFF000000:
            return _i32(ref)
        if ref in env:
            return env[ref]
        if ref & 0xFFFF0000 == A2:
            return 0  # Same zero-initialized runtime bank as ReplayEngine.
        if ref not in self.pos:
            raise ValueError(f"未建模的读取 {ref:#x}")
        return ("r", self.pos[ref])

    def tree(self, tree, env):
        if isinstance(tree, int):
            return self.read(tree, env)
        return _expr(tree[0], self.tree(tree[1], env), self.tree(tree[2], env))

    def walk(self, s, start, initial=None):
        """Symbolically follow a single file. Guards refer to segment inputs."""
        self.script, self.pc = s, start
        block, code, skip = self.table(s)
        # Gallery replay [0]=1 never belongs to a new-game prefix.
        pending = [(start, {LOCAL: 0, **(initial or {})}, (), (), (), ())]
        while pending:
            pc, env, req, ops, stack, lines = pending.pop()
            seen = set()
            while True:
                self.pc = pc = skip[pc]
                if (pc, stack) in seen:
                    raise ValueError(f"段内循环 {s}@{pc:#x}")
                seen.add((pc, stack))
                op, text, nxt = code[pc]
                if op in (0x54, 0x5A, 15, 1, 0x8E):
                    if stack:
                        raise ValueError(f"跨段调用栈 {s}@{pc:#x}")
                    dest = self.vm.block_name(text) if op == 15 else None
                    if op == 15 and not dest:
                        raise ValueError(f"缺少目标 {text}")
                    yield op, pc, dest, req, ops, lines
                    break
                if op == 0x50:
                    # Only coalesce runs visited in program order. Never span
                    # a skipped dialogue branch or an intervening state write.
                    if lines and lines[-1][2] == len(ops) and self.next_mes[s].get(lines[-1][1]) == pc:
                        lines = lines[:-1] + ((lines[-1][0], pc, len(ops)),)
                    else:
                        lines += ((pc, pc, len(ops)),)
                elif op == 0x1D:
                    tree, alt = self.vm.if_tree(s, pc)
                    test = self.tree(tree, env)
                    if isinstance(test, tuple):
                        pending.append((alt, dict(env), req + (("!", test),), ops, stack, lines))
                        req += (test,)
                    elif not test:
                        nxt = alt
                elif op == 0x1E:
                    ref, cases, fallback = self.vm.switch_table(s, pc)
                    val = self.read(ref, env) if ref & 0xE0000000 == TEMP else _i32(ref)
                    if isinstance(val, tuple):
                        for k, to in cases.items():
                            pending.append((to, dict(env), req + (("==", val, k),), ops, stack, lines))
                        # The miss edge excludes every explicit key, regardless
                        # of the key stored in the default row.
                        req += tuple(("!=", val, k) for k in cases)
                        nxt = fallback
                    else:
                        nxt = cases.get(_i32(val), fallback)
                    if not nxt:
                        yield 1, pc, None, req, ops, lines
                        break
                elif op in (6, 26):
                    if op == 26:
                        stack += (nxt,)
                    nxt = U32.unpack_from(block, pc + 1)[0]
                elif op in (7, 27):
                    nxt, stack = stack[-1], stack[:-1]
                elif op in (0x78, 0x79):
                    ref = U32.unpack_from(block, pc + 1)[0]
                    if ref & 0xFFFF0000 != TEMP:
                        raise ValueError("未建模的视觉查询")
                    env[ref] = 0
                elif op in (18, 21, 22, 23):
                    ref = U32.unpack_from(block, pc + 1)[0]
                    bank = ref & 0xFFFF0000
                    if op == 22:
                        src = U32.unpack_from(block, pc + 5)[0]
                        value = self.read(src, env)
                        effect = ("c", self.pos[src]) if src in self.pos else ("=", value)
                    else:
                        value = int(bool(block[pc + 5])) if op == 18 else unpack_from("<i", block, pc + 5)[0]
                        effect = ("=", value)
                        if op == 23:
                            old = self.read(ref, env)
                            effect = ("+", value)
                            value = ("+", old, value) if isinstance(old, tuple) else _i32(old + value)
                    if ref in self.pos:
                        tag, v = effect
                        if not (tag == "+" and v == 0) and env.get(ref) != value:
                            ops += ((tag, self.pos[ref], v),)
                    elif bank not in (TEMP, SYSTEM, A2):
                        raise ValueError(f"未建模的写入 {ref:#x}")
                    env[ref] = value
                else:
                    raise ValueError(f"未建模的指令 {op:#x}")
                pc = nxt

    def link(self, source, choice, s, start):
        for op, pc, dest, req, ops, lines in self.walk(s, start):
            if op == 0x54:
                dest = self.vm.menu_by_key[s.casefold(), pc]["id"]
            elif op == 0x5A:
                dest = self.vm.map_by_script[s.casefold()]["id"]
                self.pages[s][pc] = ops
            elif op == 0x8E:
                self.endings[s] = pc
                lines += ((pc, pc, len(ops)),)
            elif dest and not dest.startswith(SCOPE_PREFIXES):
                if not dest.startswith("1st/day04_"):
                    raise ValueError(f"未处理的跳转 {s} → {dest}")
                dest = None
            if dest == source and choice >= 0:
                # A repeated inspection can set only its own local bit.
                # Count first visits, but retain Mes stops on revisits too.
                if (len(ops) != 1 or ops[0][::2] != ("=", 1)
                        or self.refs[ops[0][1]] & 0xFFFF0000 != LOCAL):
                    raise ValueError(f"未证实单调的重复菜单 {source}")
                self.repeats.setdefault(source, set()).add(ops[0][1])
            self.edges[source].append((dest, choice, req, ops, lines))

    def map_choices(self, node, s):
        # Probe *both* pages, including later FileJumps from a shared place.
        # Each page sets Prm[1] and clears #9 on entry. Derive the navigation
        # prefix from its actual place and prove reapplying it is idempotent.
        nid = node["id"]
        page_ops, events = {}, defaultdict(list)
        for page in self.pages[s]:
            for place in self.vm.preload_map_places(s, page):
                for op, pc, dest, req, ops, lines in self.walk(s, place["target"]):
                    if op == 0x5A:
                        if req or lines or any(t != "=" for t, _, _ in ops):
                            raise ValueError(f"复杂翻页 {s}@{pc:#x}")
                        page_ops[pc] = ops
                    elif op == 15 and "/etc_" not in dest:
                        events[dest].append((page, req, ops))
                    elif op != 15:
                        raise ValueError(f"未处理的地点 {s}@{pc:#x}")
        for pc, entry in self.pages[s].items():
            writes = {i: v for t, i, v in entry if t == "="}
            if any(writes.get(i) != v for _, i, v in page_ops[pc]):
                raise ValueError(f"翻页效果不一致 {s}@{pc:#x}")
        page_day = {}
        for ops in self.pages[s].values():
            for t, i, v in ops:
                if t == "=" and self.refs[i] in (PRM | 10, LOCAL | 8):
                    page_day[self.refs[i]] = v
        for i, it in enumerate(node["items"]):
            event = it["event"]
            if len(events[event]) != 1:
                raise ValueError(f"地图地点不唯一 {s} → {event}")
            page, req, prefix = events[event][0]
            nav = page_ops[page]
            if any(_reads(req, k) for _, k, _ in nav):
                raise ValueError("地点条件依赖翻页写入")
            ops = nav + prefix
            if not event.startswith("1st/nig_"):
                self.edges[nid].append((event, i, req, ops, ()))
                continue
            # Specialize the shared side scripts to the actual caller and
            # location. The visit counter is monotonically increasing.
            env = dict(page_day)
            for tag, k, v in ops:
                if tag == "=":
                    env[self.refs[k]] = v
            side = f"{nid}:{i}"
            self.sides[side] = event
            self.edges[nid].append((side, i, req, ops, ()))
            for op, pc, to, guard, effects, lines in self.walk(event, ENTRY, env):
                if to and to != s:
                    raise ValueError(f"支线返回异常 {event} → {to}")
                self.edges[side].append((to, -1, guard, effects, lines))

    def compile(self, nodes):
        self.next_mes = {}
        for s in self.vm.blocks:
            if s.startswith(SCOPE_PREFIXES + ("1st/nig_",)):
                mes = [p for p, op, _ in self.vm.script_data(s)["seq"] if op == 0x50]
                self.next_mes[s] = dict(zip(mes, mes[1:]))
        for s in sorted(self.next_mes):
            if s.startswith(SCOPE_PREFIXES):
                self.pages[s] = {}
                self.checked(s, self.link, s, -1, s, ENTRY)
        for n in nodes:
            nid = n["id"]
            if not nid.startswith(SCOPE_PREFIXES) or n.get("scene"):
                continue
            s = nid.split("#")[0]
            self.menus[nid] = s
            if n["map"]:
                self.checked(s, self.map_choices, n, s)
            else:
                self.checked(s, self.menu_choices, n, s)

    def menu_choices(self, node, s):
        self.pc = node["menuOffset"]
        rows = self.vm.preload_menu_choices(s, self.pc)
        self.choice_pcs[node["id"]] = [row["pc"] for row in rows]
        # Use the VM's text/number disambiguation, even for reordered items.
        machine = self.vm.create_machine()
        for i in range(len(node["items"])):
            row = machine._choose_menu_option(node, i, rows)
            self.link(node["id"], i, s, row["target"])

    def checked(self, script, fn, *args):
        self.script, self.pc = script, ENTRY
        try:
            fn(*args)
        except (ValueError, ReplayError) as exc:
            self.unsupported.append(dict(script=self.script, pc=hex(self.pc), reason=str(exc)))


def _reads(tree, index):
    return (isinstance(tree, (list, tuple)) and
            (tree == ("r", index) or any(_reads(x, index) for x in tree)))

def _fields(t):
    if isinstance(t, (tuple, list)):
        if t and t[0] == "r":
            yield t[1]
        else:
            for child in t:
                yield from _fields(child)


def _consistent(req):
    equals = {}
    for t in req:
        if ("!", t) in req:
            return False
        if t[0] == "==" and isinstance(t[2], int):
            if equals.setdefault(t[1], t[2]) != t[2]:
                return False
    return True


def _project_history(edges, index):
    """Existentially eliminate one historical bit at its sole read site.

    The two continuations are distinguished by script until the join, then
    by the local event bit. Histories are not extra player decisions.
    """
    def replace(expr, bit):
        if not isinstance(expr, tuple):
            return expr
        if expr[0] == "r":
            return bit if expr[1] == index else expr
        if expr[0] == "!":
            x = replace(expr[1], bit)
            return ("!", x) if isinstance(x, tuple) else not x
        return _expr(expr[0], replace(expr[1], bit), replace(expr[2], bit))

    sites = set()
    for n, rows in edges.items():
        for row in rows:
            if not _reads(row[2], index):
                continue
            sites.add((n, row[1]))
            possible = False
            for bit in (0, 1):
                guard = True
                for term in row[2]:
                    guard = _expr("&&", guard, replace(term, bit))
                possible = _expr("||", possible, guard)
            if possible is False:
                raise ValueError(f"不可达的历史条件 {n}")
            row[2] = () if possible is True else (possible,)
    if len(sites) > 1:
        raise ValueError(f"多个相关的历史读取点 {sites}")


def _schedule(c):
    """Unroll bounded map returns and monotone inspection menus.
    Store repeated names, not copies of edges or concrete game states."""
    group, members, limit = {}, {}, {}
    for nid, bits in c.repeats.items():
        limit[nid] = len(bits)
    for s, pages in c.pages.items():
        if not pages:
            continue
        nid = c.vm.map_by_script[s.casefold()]["id"]
        sides = [to for to, *_ in c.edges[nid] if to in c.sides]
        members[s] = [s, nid, *sides]
        group.update(dict.fromkeys(members[s], s))
        limit[s] = 0
        counters = set()
        for to, _, req, ops, _ in c.edges[nid]:
            if to not in sides or not any(edge[0] for edge in c.edges[to]):
                continue
            [(idx, delta)] = [(k, v) for op, k, v in ops if op == "+"]
            counters.add(idx)
            def tests(t):
                if isinstance(t, tuple):
                    if t[0] in ("<", "<=") and t[1] == ("r", idx) and isinstance(t[2], int):
                        # The guard tests the count *before* the +1 visit.
                        yield t[2] + (t[0] == "<=")
                    elif t[0] == "&&":
                        yield from tests(t[1])
                        yield from tests(t[2])
            bounds = [v for t in req for v in tests(t)]
            if not bounds or delta != 1 or len(counters) != 1:
                raise ValueError(f"未证实有界的地图返回 {nid}")
            limit[s] = max(limit[s], min(bounds))
    graph = TopologicalSorter()
    for src, edges in c.edges.items():
        a = group.get(src, src)
        graph.add(a)
        for to, *_ in edges:
            b = group.get(to, to)
            if b and a != b:
                graph.add(b, a)
    order = []
    for n in graph.static_order():
        order.extend(members.get(n, [n]) * (limit.get(n, 0) + 1))
    return order


def _initial(dag, gate, mirror):
    state = [0] * dag["width"]
    for i in dag["roots"][str(gate)]:
        state[i] = 1
    state[dag["mirror"][0]] = int(bool(mirror))
    return tuple(state)


def _add_masks(dag):
    """Exact reachability, projecting away only fields dead for *all* later
    guards. Scores are retained whenever control flow actually reads them."""
    graph = dag["transitions"]
    live = defaultdict(set)
    for n in reversed(dag["order"]):
        for to, _, guard, ops, *_ in graph[n]:
            need = live[to].copy()
            for op, i, v in reversed(ops):
                if i in need and op != "+":
                    need.remove(i)
                    if op == "c":
                        need.add(v)
            live[n].update(need, _fields(guard))
    for g in range(4):
        pending = defaultdict(dict)
        for mirror in (0, 1):
            root = _initial(dag, g, mirror)
            pending[dag["start"]][root] = root
        for n in dag["order"]:
            for state in pending.pop(n, {}).values():
                for edge in graph[n]:
                    to, _, guard, ops, _lines, _ = edge
                    if all(_value(t, state) for t in guard):
                        edge[-1] |= 1 << g
                        if to:
                            nxt = _apply(state, ops)
                            if n == to and nxt == state:
                                continue
                            pending[to][tuple(nxt[i] for i in live[to])] = nxt
        if any(pending.values()):
            raise ValueError(f"地图展开不足 {list(pending)}")


def dag_gate_reach(dag):
    reach = {g: set() for g in range(4)}
    for n, edges in dag["transitions"].items():
        for to, i, _, _, _, mask in edges:
            for g in reach:
                if mask & (1 << g):
                    reach[g].add(n)
                    if i >= 0:
                        reach[g].add(f"{n}:{i}")
                    if to:
                        reach[g].add(to)
                        reach[g].add(to + "#scene")
    return reach


def _overnight(dag, pos):
    """Factor independent side visits before the second overnight reset.

    A story selection rewrites the page and navigation bit. The only other
    effects of a side visit are location, counters and local side flags.
    Verify that projection against *all* compiled story and side edges.
    """
    graph = dag["transitions"]
    carry = [pos[i] for i in (PRM | 11, PRM | 12, LOCAL | 27, LOCAL | 35)]
    daily = {pos[PRM | i] for i in (24, 25)} | {pos[LOCAL | i] for i in range(10, 16)}
    nav = {pos[PRM | 1], pos[LOCAL | 8], pos[LOCAL | 9]}
    side_fields = daily | set(carry)
    maps = sorted({k.split(":")[0] for k in dag["sideScripts"]
                   if k.startswith(("1st/day01_", "1st/day02_"))})
    for n, edges in graph.items():
        if n in dag["sideScripts"]:
            continue
        for to, _, req, ops, *_ in edges:
            if to in dag["sideScripts"]:
                continue
            if side_fields.intersection(_fields(req)) or any(
                    op == "c" and v in side_fields for op, _, v in ops):
                raise ValueError(f"主线依赖支线记录 {n}")
            if any(i in side_fields and (op != "=" or v or not n.endswith("_01a"))
                   for op, i, v in ops):
                raise ValueError(f"主线修改支线记录 {n}")
            if n in maps and not {pos[PRM | 1], pos[LOCAL | 9]} <= {
                    i for op, i, _ in ops if op == "="}:
                raise ValueError(f"主线未重新定位地图页 {n}")

    states = {(0,) * dag["width"]: (1, {})}
    for nid in maps:
        moves = []
        for to, ci, req, ops, _, gate in graph[nid]:
            if to not in dag["sideScripts"]:
                continue
            [(back, _, cond, writes, _, mask)] = graph[to]
            if (cond or back != nid.split("#")[0] or gate != 15 or mask != 15
                    or not set(_fields(req)) <= daily
                    or any(i not in side_fields | nav or op == "c" for op, i, _ in (*ops, *writes))):
                raise ValueError(f"支线依赖主线或周目 {to}")
            moves.append((ci, req, [x for x in (*ops, *writes) if x[1] in side_fields]))
        # Merge by state at every return, then forget fields reset by _01a.
        out = {}
        while states:
            layer = {}
            for state, (count, hits) in states.items():
                _merge(out, state, count, hits)
                for ci, guard, ops in moves:
                    if all(_value(t, state) for t in guard):
                        _merge(layer, _apply(state, ops), count, hits, (nid, ci))
            states = layer
        states = out
        if nid.endswith("_mp2#0"):
            day = int(nid.split("_")[0].removeprefix("1st/day"))
            reset = f"1st/day{day+1:02}_01a"
            for _, _, _, ops, *_ in graph[reset]:
                if {i for _, i, _ in ops if i in side_fields} != daily:
                    raise ValueError(f"跨日清零范围改变 {reset}")
            states = {}
            for state, (count, hits) in out.items():
                key = tuple(0 if i in daily else x for i, x in enumerate(state))
                _merge(states, key, count, hits)
    return dict(fields=carry, maps=maps, rows=[
        ([state[i] for i in carry], count, [list(hits.get(n, {}).items()) for n in maps])
        for state, (count, hits) in states.items()])


def build_transition_dag(engine, nodes, prm_fields=(), flag_fields=(),
                         scene_by_script=None, system_flags=None):
    """All target scripts come from the VM, including those without UI nodes."""
    refs = scan_early_references(engine.blocks, SCOPE_PREFIXES + ("1st/nig_",))
    pf = sorted(set(prm_fields) | set(refs["prmWrites"] + refs["prmReads"]))
    ff = sorted(set(flag_fields) | set(refs["flagWrites"] + refs["flagReads"]))
    comp = Compiler(engine, pf, ff)
    comp.compile(nodes)
    # Fix the VM prologue context for this table. System bits are never
    # part of save matching. 0/6 are reconstructed from that slot's gates.
    system = engine.system_flags if system_flags is None else system_flags
    roots = {}
    for g in range(4):
        inputs = {6: g & 1, 0: g >> 1}
        for i in (9, 10):
            inputs[i] = i < len(system) and system[i]
        roots[str(g)] = [comp.pos[SYSTEM | k] for k, v in inputs.items() if v]
    # Do not infer from an incomplete graph. Keep diagnostics in the page.
    # [7] affects local [18] and day02_01b dialogue only. If an investigation
    # resets [18], both histories give the same choice prefix. Use a single
    # representative even when the saved [18] now describes an inspection.
    dag = dict(version=2, start="1st/start", roots=roots, width=len(comp.refs),
               gateFields=list(GATE_FIELDS), prmFields=pf, flagFields=ff,
               mirror=[comp.pos[SYSTEM | 7], 18], decisionNodes=list(comp.menus),
               menuOffsets={n["id"]: n["menuOffset"] for n in nodes
                            if n["id"] in comp.menus and n.get("menuOffset")},
               choicePcs=comp.choice_pcs, order=[], transitions={}, sideScripts=comp.sides,
               repeats=sorted(comp.repeats), endings=comp.endings,
               unsupported=comp.unsupported)
    dag["stageNodes"] = sorted(set(comp.menus) | {
        name + "#scene" for name in comp.next_mes})
    if comp.unsupported:
        return dag
    try:
        dag["order"] = _schedule(comp)
        transitions = dag["transitions"]
        for n in dict.fromkeys(dag["order"]):
            transitions[n] = [[to, i, tuple(dict.fromkeys(req)), ops, lines, 0]
                              for to, i, req, ops, lines in comp.edges[n] if _consistent(req)]
        _project_history(transitions, comp.pos[SYSTEM | 8])
        _add_masks(dag)
        for n, edges in transitions.items():
            transitions[n] = [edge for edge in edges if edge[-1]]
        dag["overnight"] = _overnight(dag, comp.pos)
    except ValueError as exc:
        comp.unsupported.append(dict(script="DAG", pc="graph", reason=str(exc)))
        dag.update(order=[], transitions={})
    return dag


def _intersect(a, b):
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    return (lo, hi) if lo <= hi else None


def _preimage(bounds, ops):
    """Backward intervals on every field. Set kills, copy transfers, add
    shifts. Hulls over alternatives never exclude a feasible concrete path."""
    need = bounds.copy()
    for op, i, v in reversed(ops):
        if i not in need:
            continue
        lo, hi = need.pop(i)
        if op == "+":
            need[i] = lo - v, hi - v
        elif op == "c":
            both = _intersect(need.get(v, (lo, hi)), (lo, hi))
            if not both:
                return None
            need[v] = both
        elif not lo <= v <= hi:
            return None
    return need


def _union(bounds, alt):
    if bounds is None:
        return alt.copy()
    for i in list(bounds):
        if i not in alt:
            del bounds[i]
        else:
            lo, hi = bounds[i]
            a, b = alt[i]
            bounds[i] = min(a, lo), max(b, hi)
    return bounds


def _stops(lines, scene, pc):
    if scene:
        return {0, *(length for _, _, length in lines)}
    return {length for a, b, length in lines if a <= pc <= b}


def _plan(dag, goal, gate, exact, prior=None):
    """Resolve the target before doing any forward work. A script name by
    itself means FileJump entry. @offset is a Mes, #0 a menu, #scene a scene."""
    script, sep, raw = goal.partition("@")
    pc = int(raw, 0) if sep else -1
    scene = script.endswith("#scene")
    script = script.removesuffix("#scene")
    suffix, plan = {}, []
    for n in reversed(dag["order"]):
        match = goal == n or (goal == dag["sideScripts"].get(n))
        here = dag["sideScripts"].get(n, n.split("#")[0]) == script
        hull, keep = (exact.copy() if match else None), []
        for to, ci, guard, ops, lines, mask in dag["transitions"][n]:
            if not mask & (1 << gate):
                continue
            if prior:
                if n in dag["overnight"]["maps"] and to in dag["sideScripts"]:
                    continue
                if to == "1st/day03_01a":
                    ops = [*ops, *prior[0]]
            stops = _stops(lines, scene, pc) if here and (scene or sep) else ()
            useful = False
            if to in suffix:
                pre = _preimage(suffix[to], ops)
                if pre is not None:
                    hull = _union(hull, pre)
                    useful = True
            for length in stops:
                pre = _preimage(exact, ops[:length])
                if pre is not None:
                    hull = _union(hull, pre)
                    useful = True
            if useful:
                keep.append((to, ci, guard, ops, stops))
        if hull is not None:
            suffix[n] = hull
            plan.append((n, match, hull, keep))
        else:
            suffix.pop(n, None)
            plan.append((n, False, None, ()))
    return reversed(plan)


def _matches(state, bounds):
    return all(lo <= state[i] <= hi for i, (lo, hi) in bounds.items())


def _merge(slot, key, count, hits, choice=None):
    # Per-node sets of choices, with multiplicities. Several side visits
    # can share one map, and a prefix missing the node has implicit mask 0.
    total, counts = slot.get(key, (0, {}))
    for n, options in hits.items():
        if choice and n == choice[0]:
            continue
        bucket = counts.setdefault(n, {})
        for mask, visits in options.items():
            bucket[mask] = bucket.get(mask, 0) + visits
    if choice:
        name, ci = choice
        old = hits.get(name, {})
        bucket = counts.setdefault(name, {})
        bit = 1 << ci
        for mask, visits in old.items():
            bucket[mask | bit] = bucket.get(mask | bit, 0) + visits
        missing = count - sum(old.values())
        if missing:
            bucket[bit] = bucket.get(bit, 0) + missing
    slot[key] = total + count, counts


def _prior(dag, goal, prm, flags):
    # Only after the normal reset. The Rinne bypass retains yesterday's
    # counters. A first nig_ FileJump precedes the write of Prm[12].
    p = lambda i: prm.get(i, prm.get(str(i)))
    if (p(10) != 3 or not goal.startswith(("1st/day03_", "1st/nig_"))
            or goal.startswith(("1st/day03_RINNE1", "1st/day03_01a#scene"))
            or goal == "1st/day03_01a" or None in (p(24), p(25)) or len(flags) <= 35):
        return None
    visits = p(24) + p(25)
    inside = goal.startswith("1st/nig_") and "@" not in goal
    if inside and visits == 1 and goal.endswith("#scene"):
        return None
    wanted = [None if visits else p(11), None if visits > int(inside) else p(12),
              flags[27], flags[35]]
    info = dag["overnight"]
    rows = [(vals, count, hist) for vals, count, hist in info["rows"]
            if all(v is None or v == x for x, v in zip(vals, wanted))]
    if not rows:
        return None
    effects = [("=", i, v) for i, v in zip(info["fields"], rows[0][0])]
    return effects, rows


def _product(info, rows, count, hits):
    # Join independent distributions only once, after solving the main path.
    # An absent map visit contributes the empty mask, including on a BE.
    weight = sum(k for _, k, _ in rows)
    for n, bucket in hits.items():
        if n not in info["maps"]:
            for mask in bucket:
                bucket[mask] *= weight
    for j, n in enumerate(info["maps"]):
        sides = defaultdict(int)
        for _, _, groups in rows:
            for mask, k in groups[j]:
                sides[mask] += k
        sides[0] = weight - sum(sides.values())
        story = hits.get(n, {})
        story[0] = count - sum(story.values())
        result = defaultdict(int)
        for x, a in story.items():
            for y, b in sides.items():
                if (x | y) and a and b:
                    result[x | y] += a * b
        hits[n] = result
    return count * weight


def solve_dag(dag, target_stage, prm, flags):
    gate = sum(1 << bit for bit, i in enumerate(dag["gateFields"])
               if i < len(flags) and flags[i])
    vals = [prm.get(i, prm.get(str(i))) for i in dag["prmFields"]]
    vals.extend(int(bool(flags[i])) if i < len(flags) else None for i in dag["flagFields"])
    exact = {i: (v, v) for i, v in enumerate(vals) if v is not None}
    bit = dag["mirror"][1]
    root = _initial(dag, gate, bit < len(flags) and flags[bit])
    pending = defaultdict(dict)
    pending[dag["start"]][root] = 1, {}
    final = {}
    prior = _prior(dag, target_stage, prm, flags) if not dag["unsupported"] else None
    for n, at, bounds, edges in _plan(dag, target_stage, gate, exact, prior):
        states = pending.pop(n, {})
        if bounds is None:
            continue
        for state, (count, hits) in states.items():
            if not _matches(state, bounds):
                continue
            if at and _matches(state, exact):
                _merge(final, 0, count, hits)
                continue
            for to, ci, guard, ops, stops in edges:
                if not all(_value(t, state) for t in guard):
                    continue
                choice = (n, ci) if ci >= 0 and not n.startswith("1st/start") else None
                if any(_matches(_apply(state, ops[:p]), exact) for p in stops):
                    _merge(final, 0, count, hits, choice)
                elif to:
                    new = _apply(state, ops)
                    if to == n and state == new:
                        continue
                    if n.startswith("1st/start") or n == "1st/day01_01b":
                        # Same normalized day01 prefix for prologue/skip choices.
                        pending[to][new] = 1, {}
                    else:
                        _merge(pending[to], new, count, hits, choice)
    total, hits = final.get(0, (0, {}))
    if prior and total:
        total = _product(dag["overnight"], prior[1], total, hits)
    evidence, ambiguity = {}, {}
    for n, options in hits.items():
        common = -1 if sum(options.values()) == total else 0
        union = 0
        for mask in options:
            common &= mask
            union |= mask
        for ci in range(common.bit_length()):
            if common & (1 << ci):
                evidence[f"{n}:{ci}"] = dict(paths=total)
        uncertain = union ^ common
        if uncertain:
            ambiguity[n] = dict(paths=total, options=uncertain.bit_count(),
                                visited=sum(v for m, v in options.items() if m & uncertain))
    return dict(stage=target_stage, paths=total, evidence=evidence,
                ambiguity=ambiguity, gate=gate)
