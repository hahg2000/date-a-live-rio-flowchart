"""Read STSC operands at instruction boundaries and test a save against story gates."""
from collections import defaultdict
from itertools import pairwise
import struct

from stsc import COMPARE, LOCAL, PRM, SYSTEM, TEMP, U32, instructions, iter_refs, parse_if, parse_switch

BANKS = {PRM: "prm", LOCAL: "flags_8100", SYSTEM: "flags_8200"}
LABELS = {TEMP: "A0", PRM: "Prm", LOCAL: "0x8100", SYSTEM: "0x8200"}
CAST = ("十香", "折纸", "四糸乃", "狂三", "琴里", "八舞", "美九")
RANK = "1st/day04_mp1"
SECOND_ROUTE = "2nd/024_03_00"
SECOND_PCS = (0x4A5, 0x4DA, 0x50F, 0x544, 0x579, 0x5AE, 0x5E3)
THIRD_ROUTE = "3rd/904_03_02"
THIRD_PCS = (0x1352, 0x1379)


def operand(ref, row, scratch):
    if ref in scratch:
        return scratch[ref]
    if ref < 0x80000000:
        return ref
    if ref >= 0xFF000000:
        return ref - 0x100000000
    bank, index = ref & 0xFFFF0000, ref & 0xFFFF
    values = row.get(BANKS.get(bank))
    if isinstance(values, dict):
        return values.get(str(index))
    if isinstance(values, list) and index < len(values):
        return values[index]
    return None  # No guessing A0/A2 or missing system flags.


def evaluate(tree, row, scratch=None):
    if scratch is None:
        scratch = {}
    if isinstance(tree, int):
        return operand(tree, row, scratch)
    op, left, right = tree
    a, b = evaluate(left, row, scratch), evaluate(right, row, scratch)
    if op == "&&":
        return conjunction(a, b)
    if op == "||":
        return disjunction(a, b)
    return None if None in (a, b) else COMPARE[op](a, b)


def formula(tree):
    if isinstance(tree, int):
        name = LABELS.get(tree & 0xFFFF0000)
        return f"{name}[{tree & 65535}]" if name else str(tree)
    op, left, right = tree
    def child(value):
        text = formula(value)
        return f"({text})" if isinstance(value, tuple) and value[0] in ("&&", "||") else text
    return f"{child(left)} {op} {child(right)}"


def reading(ref, row):
    value = evaluate(ref, row)
    return f"{formula(ref)} = {value if value is not None else '未知'}"


def negate(v):
    return None if v is None else not v


def conjunction(*values):
    if False in values:
        return False
    return None if None in values else True


def disjunction(*values):
    if True in values:
        return True
    return None if None in values else False


def ranking_steps(block, trees):
    """One forward-only 6/29 ranking table for the exporter and offline trial."""
    entry = U32.unpack_from(block, 0x104)[0]
    if block[0x103] != 0x1A or block[entry] != 0x12 or U32.unpack_from(block, entry+1)[0] != LOCAL + 22:
        raise ValueError("day04_mp1 的评分子程序已变化")
    steps = {}
    for (pc, cmd, _), (nxt, _, _) in pairwise(instructions(block)):
        if pc < entry:
            continue
        if cmd == 0x1B:
            targets = {no for _, _, no in steps.values()}
            for tree, yes, _ in steps.values():
                if tree is not None:
                    targets.update(yes.values() if isinstance(tree, int) else [yes])
            if targets - steps.keys() != {pc}:
                raise ValueError("评分子程序跳转越界")
            return steps
        if cmd == 0x1D:
            tree, otherwise = trees[pc]
            steps[pc] = (tree, nxt, otherwise)
        elif cmd == 0x1E:
            steps[pc] = parse_switch(block, pc)
        elif cmd == 0x06:
            steps[pc] = (None, [], U32.unpack_from(block, pc+1)[0])
        elif cmd in (0x12, 0x15, 0x17):
            ref = U32.unpack_from(block, pc+1)[0]
            value = block[pc+5] if cmd == 0x12 else struct.unpack_from("<i", block, pc+5)[0]
            steps[pc] = (None, [("+" if cmd == 0x17 else "=", ref, value)], nxt)
        else:
            raise ValueError(f"评分子程序中存在未知指令 @{pc:#x}")
    raise ValueError("评分子程序缺少返回指令")


def map_candidates(steps, row, trace=None):
    """Use private scratch values, never replace the save's local flags."""
    scratch = {}
    pc = next(iter(steps))
    for _ in range(len(steps)+1):
        if pc not in steps:
            return [scratch.get(LOCAL + i) for i in range(22, 27)]
        tree, yes, no = steps[pc]
        if tree is None:
            for op, ref, value in yes:
                scratch[ref] = value if op == "=" else scratch[ref] + value
            pc = no
            continue
        result = evaluate(tree, row, scratch)
        switch = isinstance(tree, int)
        if trace is not None:
            trace.append((pc, None if switch else tree, result, scratch.copy()))
        if result is None:
            return [None] * 5
        pc = yes.get(result, no) if switch else (yes if result else no)
    raise ValueError("评分子程序未返回")


def rank_reason(i, flag, row, trace, trees):
    """Filter the executed tests to one character, up to the first successful write."""
    score, wins, bit = PRM + 2 + i, TEMP + 11 + i, LOCAL + 22 + i
    total = TEMP + 10
    name = CAST[i]
    points = evaluate(score, row)
    lines, lower, tied, higher = [], [], [], []
    picked = None
    for pc, tree, ok, scratch in trace:
        if scratch.get(bit):
            break  # Later passes see reset counters, not the original comparisons.
        if tree is None:
            lines.append(f"@{pc:#x} switch Prm[28] = {ok}")
            continue
        refs = list(iter_refs(tree))
        if refs[0] == score:
            if PRM + 2 <= refs[1] <= PRM + 6:
                other = CAST[refs[1] - PRM - 2]
                other_score = evaluate(refs[1], row)
                if ok is not None:
                    if other_score == points:
                        tied.append(other + ("（计入）" if ok else "（不计）"))
                    else:
                        (lower if ok else higher).append(f"{other} {other_score} 分")
        elif wins in refs or bit in refs:
            if ok:
                picked = (scratch[wins], scratch[total], wins in refs)
        elif refs[0] != LOCAL + 29 and not (refs[0] == PRM + 28 and i in (1, 2)):
            continue
        mark = "?" if ok is None else "✓" if ok else "×"
        lines.append(f"{mark} @{pc:#x} {formula(tree)}")
    if flag is None:
        why = f"{name}的排名输入不完整，无法推算。"
    elif i >= 3 and evaluate(LOCAL + 29, row) == 0:
        tie_pc = 0xF5E if i == 3 else 0x1001
        why = f"{name} {points} 分。#29 = 0，未进入五人比较。需 #29 = 1，推算的 #{22+i} 才可能置位。"
        lines.append(f"未执行 @{tie_pc:#x} {formula(trees[tie_pc][0])}")
    else:
        why = f"{name} {points} 分。"
        if lower:
            why += "高于" + "、".join(lower) + "。"
        if tied:
            why += "同分对手有" + "、".join(tied) + "。"
        if higher:
            why += "低于" + "、".join(higher) + "。"
        if points <= 0:
            why += "分数未超过 0，跳过比分。"
        if flag and picked:
            count, before, by_score = picked
            how = "按分入选" if by_score and count else "补位入选"
            why += f"命中 {count} 项，{how}（此前已选 {before} 人）。"
        elif not flag:
            why += f"命中 {scratch[wins]} 项，补位时已有 {scratch[total]} 人，名额已满。"
        lines.append(f"{formula(wins)} 为比较命中数，A0[10] 为已选人数。")
    return why, "\n".join(lines)


class ScriptConditions:
    def __init__(self, blocks):
        self.blocks = blocks
        self.refs, self.trees = {}, {}
        self.count = 0
        all_ids = defaultdict(set)
        for name, block in blocks.items():
            refs, trees = defaultdict(set), {}
            for pc, cmd, _ in instructions(block):
                if cmd == 0x1D:
                    trees[pc] = parse_if(block, pc)
                    values = iter_refs(trees[pc][0])
                elif cmd in (0x12, 0x15, 0x17, 0x1E):
                    values = [U32.unpack_from(block, pc + 1)[0]]
                elif cmd == 0x16:
                    values = struct.unpack_from("<II", block, pc + 1)
                else:
                    continue
                for value in values:
                    bank = value & 0xFFFF0000
                    if bank in BANKS:
                        refs[BANKS[bank]].add(value & 65535)
                        all_ids[bank].add(value & 65535)
            self.count += len(trees)
            self.refs[name] = {k: sorted(v) for k, v in refs.items()}
            self.trees[name] = trees
        self.max_local, self.max_system = max(all_ids[LOCAL]), max(all_ids[SYSTEM])
        self.parameters = all_ids[PRM]
        if RANK in blocks:
            self.ranking = ranking_steps(blocks[RANK], self.trees[RANK])

    def unlock_rules(self):
        """Read the ending checks separately from the flags restored on a new run."""
        result = {}
        for key, script, pcs, start, restore in (
            ("rinne", "1st/day07_03b", (0x1B7, 0x1FD, 0x243), "1st/start01", 0x4D),
            ("maria", "2nd/601_18_01", (0x10F7, 0x113D, 0x1183, 0x11C9), "2nd/001_00_00", 0x59),
        ):
            required = []
            for pc in pcs:
                tree, skip = self.trees[script][pc]
                for test in (tree[1:] if tree[0] == "&&" else (tree,)):
                    op, ref, value = test
                    if op != "==" or ref & 0xFFFF0000 != SYSTEM or value != 1:
                        raise ValueError(f"结局判定已变化 {script}@{pc:#x}")
                    required.append(ref - SYSTEM)
            # All failed tests skip the final System flag write. The opening
            # script reads that same flag and sets the playthrough-local one.
            op, system, value = self.trees[start][restore][0]
            local_pc = next(pc for pc, _, _ in instructions(self.blocks[start]) if pc > restore)
            command, local, enabled = struct.unpack_from("<BIB", self.blocks[start], local_pc)
            if (op != "==" or value != 1 or system & 0xFFFF0000 != SYSTEM
                    or any(self.trees[script][pc][1] != skip for pc in pcs)
                    or struct.unpack_from("<BIB", self.blocks[script], skip-6) != (0x12, system, 1)
                    or command != 0x12 or enabled != 1 or local & 0xFFFF0000 != LOCAL):
                raise ValueError(f"周目解锁条件已变化 {script} / {start}")
            result[key] = dict(required=required, system=system-SYSTEM, local=local-LOCAL)
        return result

    def trial_rules(self, nodes):
        """Project only the forward checks needed by the file:// page."""
        fields = [PRM+i for i in (2, 3, 4, 5, 6, 28)] + [LOCAL+29]
        fields += [LOCAL+i for i in range(22, 27)] + [TEMP+i for i in range(10, 16)]

        def expr(t):
            if isinstance(t, int):
                return ["r", fields.index(t)] if t >= 0x80000000 else t
            return [t[0], expr(t[1]), expr(t[2])]

        steps = {}
        for pc, (tree, yes, no) in self.ranking.items():
            if tree is None:
                yes = [[op, fields.index(ref), v] for op, ref, v in yes]
            steps[pc] = [None if tree is None else expr(tree), yes, no]

        def threshold(script, pc, index):
            op, field, limit = self.trees[script][pc][0]
            if op != ">=" or field != PRM + index:
                raise ValueError(f"计分条件已变化 {script}@{pc:#x}")
            return limit

        entry = [threshold(SECOND_ROUTE, pc, 258+i) for i, pc in enumerate(SECOND_PCS)]
        endings = [threshold(THIRD_ROUTE, pc, i) for pc, i in zip(THIRD_PCS, (523, 522))]
        sides = {}
        for node in nodes:
            if not node["map"]:
                continue
            script = node["id"].split("#")[0]
            [(counter, limit)] = {(field-PRM, limit) for (op, field, limit), _ in self.trees[script].values()
                                  if op == "<" and field in (PRM+24, PRM+25, PRM+282)}
            sides[node["id"]] = [counter, limit]
        return dict(rankStart=next(iter(steps)), rank=steps, entry=entry, endings=endings, sides=sides,
                    unlocks=self.unlock_rules())

    def checks(self, path, row):
        """Only report the active title's local predicates, never future outcomes."""
        out = {}

        def add(key, name, state, rule, source, refs=()):
            out[key] = dict(name=name, ok=state, rule=rule, source=source)
            for bank in (LOCAL, SYSTEM):
                ids = [ref & 65535 for ref in refs if ref & 0xFFFF0000 == bank]
                if ids:
                    out[key][BANKS[bank]] = ids

        def test(key, name, script, pc):
            tree = self.trees[script][pc][0]
            ok = evaluate(tree, row)
            refs = list(iter_refs(tree))
            add(key, name, ok, formula(tree), f"{script} @ {pc:#x}", refs)
            if script.startswith("1st/"):
                out[key]["why"] = " · ".join(reading(v, row) for v in refs if v & 0xFFFF0000 in BANKS)
            return ok

        if path.startswith("1st/"):
            rank = RANK
            trace = []
            candidates = map_candidates(self.ranking, row, trace)
            for i, flag in enumerate(candidates):
                why, steps = rank_reason(i, flag, row, trace, self.trees[rank])
                pc = (0x665, 0x3EE, 0x691, 0x60D, 0x639)[i]
                gate = self.trees[rank][pc][0]
                add(f"rank{i}", "6/29 · " + CAST[i], None if flag is None else bool(flag),
                    f"{steps}\n推算入口 @{pc:#x} {formula(gate)}", f"{rank} @ 0x72a",
                    [LOCAL + 29, LOCAL + 22 + i])
                out[f"rank{i}"]["why"] = why
            test("rinne", "凛祢线入口", "1st/day02_RINNE3", 0x7AD)
            # The five guarded menu entries have a sixth, fallback Touka choice.
            menu = "1st/day04_03"
            choices = [test(f"with{i}", "同行 · " + CAST[i], menu, pc)
                       for i, pc in enumerate((0x171, 0x237, 0x1A7, 0x26D, 0x1DD))]
            if all(v is not None for v in choices):
                fallback = self.trees[menu][0x2C7][0]
                if evaluate(fallback, row, {TEMP + 10: sum(choices)}):
                    out["with0"].update(fallback=True,
                        why="0x8100[22] = 0，五个常规选项均未出现，菜单补上十香。",
                        rule=f"常规 {out['with0']['rule']}\n回退 {formula(fallback)}（可选人数）",
                        source=f"{menu} @ 0x171 / 0x2c7")
            for i, pc in enumerate((0x6C4, 0x674, 0xA93, 0x9F3, 0xA43)):
                test(f"date{i}", "6/30 · " + CAST[i], "1st/day05_mp2", pc)
            # The counters set Prm[14] as a sentinel. The switch uses Prm[8].
            route = "1st/day05_02"
            offsets = (0x21D, 0x252, 0x287, 0x2BC, 0x2F1)
            tests = [self.trees[route][pc][0] for pc in offsets]
            hits = [evaluate(test, row) for test in tests]
            ready = disjunction(*hits)
            needed = ("进度未知" if ready is None else "五项进度均不等于 2" if not ready else
                      f"{formula(tests[hits.index(True)][1])} 已等于 2，可按角色分流")
            progress_rules = "\n".join(f"@{pc:#x} {formula(test)}" for pc, test in zip(offsets, tests))
            sentinel = formula(self.trees[route][0x321][0])
            ref, routes, _ = parse_switch(self.blocks[route], 0x384)
            for code, dest in sorted(routes.items()):
                matches = evaluate(("==", ref, code), row)
                key = f"route{code-1}"
                add(key, CAST[code-1] + "个人线", conjunction(matches, ready),
                    f"@0x384 switch {formula(ref)} → case {code} @ {dest:#x}", route)
                out[key]["prerequisite"] = (f"进度检查，任一命中即可\n{progress_rules}\n"
                                            f"均未命中时，@0x321 {sentinel}，跳过分流")
                progress = tests[code-1][1]
                out[key]["why"] = f"{reading(progress, row)} · {reading(ref, row)}（需 {code}）\n{needed}"
        elif path.startswith("2nd/"):
            test("maria", "或守线入口", "2nd/008_00_00", 0x10F3)
            route = SECOND_ROUTE
            remaining = True
            for i, pc in enumerate(SECOND_PCS):
                key = f"route{i}"
                ok = test(key, CAST[i] + "入线", route, pc)
                if i:
                    out[key]["rule"] += "，且此前角色均未命中"
                out[key]["ok"] = conjunction(remaining, ok)
                remaining = conjunction(remaining, negate(ok))
            add("fail", "未进入角色路线", remaining,
                "七个角色均未命中", route)
            for i, (script, pc) in enumerate((
                    ("601_14_01", 0x1817), ("602_14_02", 0x1E61), ("603_14_03", 0x184B),
                    ("604_34_04", 0x1C20), ("605_14_05", 0x1619), ("606_14_50", 0xEF1),
                    ("607_14_24", 0x151D))):
                good = test(f"good{i}", CAST[i] + "好结局", "2nd/" + script, pc)
                rule = out[f"good{i}"]["rule"]
                add(f"normal{i}", CAST[i] + "普通结局", negate(good),
                    "不满足 " + rule, "2nd/" + script)
            for i, pc in enumerate((0xF13, 0xF49)):
                side = evaluate(self.trees["2nd/606_14_50"][pc][0], row)
                good = out["good5"]["ok"]
                if good is not None and good == (i == 0):
                    for n, title in enumerate(("耶俱矢", "夕弦")):
                        add(f"twin{n}", title + ("好结局" if good else "普通结局"),
                            None if side is None else side == (n == 0),
                            f"0x8200[276] == {1-n}", "2nd/606_14_50", [SYSTEM + 276])
        elif path.startswith("3rd/"):
            route = THIRD_ROUTE
            # Only the second answer enters this chain. FileJump exits immediately.
            b, a = (self.trees[route][pc][0] for pc in THIRD_PCS)
            first, second = evaluate(b, row), evaluate(a, row)
            for i, (title, ok, rule) in enumerate((
                ("鞠奈", first, formula(b)),
                ("或守", conjunction(negate(first), second),
                 f"非 ({formula(b)}) 且 {formula(a)}"),
                ("凛绪与凛祢", conjunction(negate(first), negate(second)),
                 f"非 ({formula(b)}) 且非 ({formula(a)})"))):
                add(f"end{i}", title + " · 03_0" + str(5-i), ok, "最终选 B 后，" + rule, route)
        return out
