"""Read-only STSC state replay for route-trial synthesis (#017 template patches).

This module executes the real Chinese STSC scripts far enough to follow the
player's chosen menus and maps. It only simulates Prm/0x8000/0x8100/0x8200/A0/A2
values; it never talks to the game process and never writes save files.
The caller (live_server / tests) supplies the decoded base state and the
current System.dat 0x8200 flags as an immutable starting reference.
"""
from __future__ import annotations

from copy import deepcopy
import struct

from stsc import U32, instructions, parse_if
from story_index import normalize

ENTRY = 0x3C
RUNTIME = 0x80000000
TEMP, PRM, LOCAL, SYSTEM, A2 = (
    0xA0000000, 0xA1000000, 0x81000000, 0x82000000, 0xA2000000)
BANKS = {
    PRM: "prm",
    TEMP: "scratch",
    RUNTIME: "flags_8000",
    LOCAL: "flags_8100",
    SYSTEM: "flags_8200",
    A2: "a2",
}
LABELS = {
    TEMP: "A0",
    PRM: "Prm",
    RUNTIME: "0x8000",
    LOCAL: "0x8100",
    SYSTEM: "0x8200",
    A2: "A2",
}
COMPARE = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<=": lambda a, b: a <= b,
    "<": lambda a, b: a < b,
    ">=": lambda a, b: a >= b,
    ">": lambda a, b: a > b,
}
FLAG_BITS = 756
MAX_STEPS = 2_000_000
PROBE_STEPS = 20_000
PROBE_DEPTH = 8


class ReplayError(Exception):
    """Simulation could not produce a safe, fully-covered state."""

    def __init__(self, message, code="simulation_error", details=None, status=400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details or {}
        self.status = status


def _i32(value):
    value = int(value) & 0xFFFFFFFF
    return value - 0x100000000 if value & 0x80000000 else value


def _ref_formula(ref):
    if ref >= 0xFF000000:
        return str(ref - 0x100000000)
    if ref < 0x80000000:
        return str(ref)
    bank, index = ref & 0xFFFF0000, ref & 0xFFFF
    name = LABELS.get(bank)
    return f"{name}[{index}]" if name else f"0x{ref:08X}"


def _tree_formula(tree):
    if isinstance(tree, int):
        return _ref_formula(tree)
    op, left, right = tree
    def child(value):
        text = _tree_formula(value)
        return f"({text})" if isinstance(value, tuple) and value[0] in ("&&", "||") else text
    return f"{child(left)} {op} {child(right)}"


def _tree_refs(tree):
    if isinstance(tree, int):
        yield tree
    else:
        yield from _tree_refs(tree[1])
        yield from _tree_refs(tree[2])


def _text_at(block, ptr):
    if not ptr:
        return ""
    try:
        end = block.index(0, ptr)
    except ValueError:
        return ""
    try:
        return block[ptr:end].decode("utf-8")
    except UnicodeDecodeError:
        return block[ptr:end].decode("utf-8", "replace")


def _same_script(a, b):
    return str(a).replace("\\", "/").casefold() == str(b).replace("\\", "/").casefold()


class ReplayEngine:
    """Decode real STSC scripts once and replay decisions from a base state."""

    def __init__(self, blocks, nodes, prm_indices, system_flags=None,
                 system_source="System.dat 0x8200"):
        self.blocks = {name: bytes(block) for name, block in blocks.items()}
        self.block_by_fold = {name.casefold(): name for name in self.blocks}
        self.nodes = list(nodes)
        self.node_by_id = {node["id"]: node for node in self.nodes}
        self.prm_indices = tuple(sorted(set(int(i) for i in prm_indices)))
        self.system_source = system_source
        self.system_flags = list(system_flags or [])
        self.menu_by_key = {}
        self.map_by_script = {}
        for node in self.nodes:
            script = node["id"].split("#", 1)[0]
            if node.get("map"):
                self.map_by_script.setdefault(script.casefold(), node)
            elif node.get("menuOffset") is not None and not node.get("scene"):
                self.menu_by_key[(script.casefold(), int(node["menuOffset"]))] = node
        self._cache = {}

    # -- script decoding -------------------------------------------------

    def block_name(self, script):
        if script in self.blocks:
            return script
        return self.block_by_fold.get(str(script).casefold())

    def script_data(self, script):
        name = self.block_name(script)
        if not name:
            raise ReplayError(f"剧本不存在：{script}", "missing_script",
                              {"script": script})
        if name not in self._cache:
            block = self.blocks[name]
            seq = list(instructions(block))
            by_pc = {}
            for i, (pc, op, text) in enumerate(seq):
                next_pc = seq[i + 1][0] if i + 1 < len(seq) else U32.unpack_from(block, 61)[0]
                by_pc[pc] = (op, text, next_pc)
            self._cache[name] = {"block": block, "seq": seq, "by_pc": by_pc, "ifs": {}}
        return self._cache[name]

    def instruction(self, script, pc):
        data = self.script_data(script)
        item = data["by_pc"].get(pc)
        if item is None:
            raise ReplayError(
                f"剧本 {script} 的程序计数器 0x{pc:X} 不在指令边界。",
                "invalid_pc", {"script": script, "pc": f"0x{pc:X}"})
        return item

    def if_tree(self, script, pc):
        data = self.script_data(script)
        trees = data["ifs"]
        if pc not in trees:
            trees[pc] = parse_if(data["block"], pc)
        return trees[pc]

    def switch_table(self, script, pc):
        """PC CHN 0x1E, handler 0x484660. First match wins. With bit 15
        set the final row is unconditional, irrespective of its key. Otherwise
        a miss resumes at the byte following the table, even for zero rows.
        This includes day05_01 @0x146: Prm[26]=1 takes the final row.
        """
        data = self.script_data(script)
        cache = data.setdefault("switches", {})
        if pc not in cache:
            block = data["block"]
            ref, count = struct.unpack_from("<IH", block, pc + 1)
            default = bool(count & 0x8000)
            size = count & 0x7FF if default else count
            fallback = pc + 7 + size * 8
            cases = {}
            for i in range(size):
                key, target = struct.unpack_from("<iI", block, pc + 7 + i * 8)
                if default and i == size - 1:
                    fallback = target
                else:
                    cases.setdefault(key, target)
            cache[pc] = (ref, cases, fallback)
        return cache[pc]

    def preload_menu_choices(self, script, show_path_pc):
        """When resuming at a saved ShowChoices anchor, recover its SetChoice rows."""
        data = self.script_data(script)
        seq = data["seq"]
        index = next((i for i, (pc, _op, _t) in enumerate(seq) if pc == show_path_pc), None)
        if index is None:
            return []
        rows = []
        j = index - 1
        while j >= 0:
            pc, op, _text = seq[j]
            if op != 0x53:
                break
            block = data["block"]
            target, text_ptr, number = struct.unpack_from("<IIH", block, pc + 1)
            rows.append({
                "target": target,
                "text": _text_at(block, text_ptr),
                "number": number,
                "pc": pc,
            })
            j -= 1
        rows.reverse()
        return rows

    def preload_map_places(self, script, map_start_pc):
        """Best-effort recovery for a future template anchored inside a map script."""
        data = self.script_data(script)
        seq = data["seq"]
        index = next((i for i, (pc, _op, _t) in enumerate(seq) if pc == map_start_pc), None)
        if index is None:
            return []
        block = data["block"]
        rows = []
        # Walk backwards only across the current linearly emitted map block.
        for pc, op, _text in reversed(seq[:index]):
            if op in (0x54, 0x5A, 0x01, 0x0F):
                break
            if op == 0x56:
                place, text_ptr, target = struct.unpack_from("<HII", block, pc + 1)
                rows.append({"place": place, "text": _text_at(block, text_ptr),
                             "target": target, "pc": pc})
        rows.reverse()
        return rows

    # -- state helpers ---------------------------------------------------

    def initial_state(self, prm=None, flags_8100=None, flags_8200=None,
                      scratch=None, a2=None):
        prm_state = {index: 0 for index in self.prm_indices}
        if prm:
            for key, value in prm.items():
                prm_state[int(key)] = int(value)
        local = list(flags_8100) if flags_8100 is not None else [0] * FLAG_BITS
        if len(local) < FLAG_BITS:
            local.extend([0] * (FLAG_BITS - len(local)))
        system = list(flags_8200) if flags_8200 is not None else list(self.system_flags)
        if not system:
            system = [0] * 636
        return {
            "prm": prm_state,
            # Runtime flags are not supplied by the save. Track only writes
            # observed during this replay, cloned with each map probe.
            "flags_8000": {},
            "flags_8100": local[:FLAG_BITS],
            "flags_8200": system,
            "scratch": dict(scratch or {}),
            "a2": dict(a2 or {}),
        }

    def _read_ref(self, ref, state, assumptions):
        if ref >= 0xFF000000:
            return ref - 0x100000000
        if ref < 0x80000000:
            return ref
        bank, index = ref & 0xFFFF0000, ref & 0xFFFF
        if bank == PRM:
            if index not in state["prm"]:
                return None
            return state["prm"][index]
        if bank == TEMP:
            return state["scratch"].get(index)
        if bank == RUNTIME:
            return state["flags_8000"].get(index)
        if bank == LOCAL:
            if 0 <= index < len(state["flags_8100"]):
                return state["flags_8100"][index]
            return None
        if bank == SYSTEM:
            if 0 <= index < len(state["flags_8200"]):
                return state["flags_8200"][index]
            return None
        if bank == A2:
            # A2 is a tiny runtime bank mirrored into Prm[22]/Prm[23]/Prm[28].
            # Real archived checkpoints have these counters at zero in the
            # supported 1st/序章..6/27 range; flag implicit reads for honesty.
            if index not in state["a2"]:
                assumptions.add(f"A2[{index}] 初始按 0 处理")
                return 0
            return state["a2"][index]
        return None

    def _eval_tree(self, tree, state, assumptions):
        if isinstance(tree, int):
            return self._read_ref(tree, state, assumptions)
        op, left, right = tree
        a = self._eval_tree(left, state, assumptions)
        b = self._eval_tree(right, state, assumptions)
        if op == "&&":
            if a is False or b is False:
                return False
            return None if a is None or b is None else True
        if op == "||":
            if a is True or b is True:
                return True
            return None if a is None or b is None else False
        if a is None or b is None:
            return None
        return COMPARE[op](a, b)

    # -- simulation ------------------------------------------------------

    def create_machine(self, decisions=(), base=None, capture_scripts=None):
        """Prepare a replay machine without running it (used by synthesis and
        by the shared 6/26 path enumerator in early_rules.py)."""
        normalized = self.normalize_decisions(decisions)
        if base and base.get("kind") != "start01":
            base_script = self.block_name(base.get("script") or "")
            if not base_script:
                raise ReplayError(f"基点模板剧本不存在：{base.get('script')}",
                                  "invalid_base_template")
            base_pc = int(base.get("pc", ENTRY))
            # Validate anchor; if a future template lacks one, refuse rather than guess.
            self.instruction(base_script, base_pc)
            state = self.initial_state(
                prm=base.get("prm"), flags_8100=base.get("flags_8100"))
            assumptions = set()
            base_label = base.get("label") or base.get("template_id") or "基点模板"
            machine = _Machine(
                self, state, base_script, base_pc, normalized,
                base_info={
                    "template_id": base.get("template_id"),
                    "label": base_label,
                    "script": base_script,
                    "pc": base_pc,
                },
                assumptions=assumptions,
                initial_snapshot=base,
                capture_scripts=capture_scripts,
            )
            if self._instruction_op(base_script, base_pc) == 0x54:
                machine.pending_choices = self.preload_menu_choices(base_script, base_pc)
            elif self._instruction_op(base_script, base_pc) == 0x5A:
                machine.map_places = self.preload_map_places(base_script, base_pc)
        else:
            state = self.initial_state()
            assumptions = set()
            start = self.block_name("1st/start")
            start_script = start or self.block_name("1st/start01")
            if not start_script:
                raise ReplayError("找不到 1st/start 或 1st/start01 剧本。",
                                  "missing_start_script")
            machine = _Machine(
                self, state, start_script, ENTRY, normalized,
                base_info={
                    "template_id": "start01",
                    "label": "start01 初始态（新周目）",
                    "script": start_script,
                    "pc": ENTRY,
                },
                assumptions=assumptions,
                capture_scripts=capture_scripts,
            )
        return machine

    def simulate(self, decisions=(), base=None, capture_scripts=None):
        """Replay ordered decisions and return the frontier state + provenance.

        base is None/start01 for a fresh new game, or a dict:
          {script, pc, prm, flags_8100, template_id, label}
        snapshot state from an archived template checkpoint.
        """
        machine = self.create_machine(decisions, base, capture_scripts)
        machine.run()
        return machine.result()

    def _instruction_op(self, script, pc):
        return self.instruction(script, pc)[0]

    def normalize_decisions(self, raw):
        if raw is None:
            return []
        if not isinstance(raw, (list, tuple)):
            raise ReplayError("decisions 必须是数组。", "invalid_decisions")
        result = []
        for i, item in enumerate(raw):
            if not isinstance(item, dict):
                raise ReplayError(f"decisions[{i}] 必须是对象。", "invalid_decisions")
            node_id = item.get("node_id", item.get("nodeId", item.get("id")))
            if not isinstance(node_id, str) or not node_id.strip():
                raise ReplayError(f"decisions[{i}] 缺少 node_id。", "invalid_decisions")
            option = item.get("option_index", item.get("optionIndex",
                     item.get("option", item.get("index", item.get("choice")))))
            if isinstance(option, bool) or not isinstance(option, int):
                raise ReplayError(
                    f"decisions[{i}].option_index 必须是从 0 开始的整数。",
                    "invalid_decisions")
            if option < 0:
                raise ReplayError(
                    f"decisions[{i}].option_index 不能为负数。", "invalid_decisions")
            result.append({"node_id": node_id.strip(), "option_index": option})
        return result


class _Machine:
    """One replay run. A tiny STSC VM restricted to state/control instructions."""

    def __init__(self, engine, state, script, pc, decisions, base_info=None,
                 assumptions=None, initial_snapshot=None, probe_mode=False,
                 probe_desired=None, capture_scripts=None):
        self.engine = engine
        self.state = state
        self.script = engine.block_name(script) or script
        self.pc = pc
        self.decisions = decisions
        self.decision_cursor = 0
        self.resolved_decisions = []
        self.call_stack = []
        self.pending_choices = []
        self.map_places = []
        self.active_map = None
        self.trace = []
        self.touched_prm = set()
        self.touched_flags = set()
        self.last_source = {}
        self.base_sources = {}
        self.base_info = base_info
        self.assumptions = assumptions if assumptions is not None else set()
        self.initial_snapshot = initial_snapshot
        self.map_pre_entries = {}
        self.system_writes = []
        self.a2_writes = []
        self.branch_count = 0
        self.seq = 0
        self.step = 0
        self.after = "开局自动剧情"
        self.probe_mode = probe_mode
        self.probe_desired = probe_desired
        self.capture_scripts = capture_scripts
        self.script_entries = {}
        self.probe_outcome = None
        self.frontier = None
        self.uncovered = []
        self.finished = False
        if probe_mode:
            return
        if initial_snapshot is not None:
            # Every field carried by a real base template is a valid source.
            for index in engine.prm_indices:
                if index in state["prm"]:
                    self.base_sources[("prm", index)] = {
                        "kind": "base_template",
                        "template_id": base_info.get("template_id"),
                        "label": base_info.get("label") or "基点模板",
                        "script": base_info.get("script"),
                        "pc": f"0x{int(base_info.get('pc', ENTRY)):X}",
                    }
            for bit in range(FLAG_BITS):
                self.base_sources[("flag_8100", bit)] = {
                    "kind": "base_template",
                    "template_id": base_info.get("template_id"),
                    "label": base_info.get("label") or "基点模板",
                    "script": base_info.get("script"),
                    "pc": f"0x{int(base_info.get('pc', ENTRY)):X}",
                }

    def branch(self, decision):
        """Clone the paused frontier machine and apply one decision.

        The cloned machine resumes at the same ShowChoices/MapStart command,
        preserving SetChoice/MapPlace rows and state. Used by early_rules.py
        so reverse deduction and forward replay share the same STSC VM.
        """
        if self.probe_mode or self.frontier is None or not self.finished:
            raise ReplayError("只能在决策边界分支。", "invalid_branch")
        child = _Machine(
            self.engine, deepcopy(self.state), self.script, self.pc, [decision],
            base_info=dict(self.base_info) if self.base_info else None,
            assumptions=set(self.assumptions), capture_scripts=self.capture_scripts)
        child.call_stack = list(self.call_stack)
        child.pending_choices = [dict(choice) for choice in self.pending_choices]
        child.map_places = [dict(place) for place in self.map_places]
        child.step = self.step
        child.after = self.after
        child.decision_cursor = 0
        return child

    # -- traces / refs ---------------------------------------------------

    def _source(self, script, pc, op_name):
        return {
            "step": self.step,
            "after": self.after,
            "script": script,
            "pc": f"0x{pc:X}",
            "op": op_name,
        }

    def _record_trace(self, script, pc, op_name, field_kind, index, old, new):
        if self.probe_mode:
            return
        source = self._source(script, pc, op_name)
        self.last_source[(field_kind, index)] = source
        if old == new:
            return
        self.seq += 1
        entry = {
            "seq": self.seq,
            "step": self.step,
            "after": self.after,
            "script": script,
            "pc": f"0x{pc:X}",
            "op": op_name,
            "kind": field_kind,
            "index": index,
            "old": old,
            "new": new,
        }
        self.trace.append(entry)

    def _write_ref(self, ref, value, script, pc, op_name):
        if ref >= 0xFF000000 or ref < 0x80000000:
            raise ReplayError(f"写入了非法立即数引用：0x{ref:08X}", "invalid_write")
        bank, index = ref & 0xFFFF0000, ref & 0xFFFF
        if bank == RUNTIME:
            # day04_mp2 initializes [3] before testing it. Never register
            # this temporary bit as a patchable 0x8100 change.
            self.state["flags_8000"][index] = int(bool(value))
            return
        if bank == PRM:
            if index not in self.engine.prm_indices and index not in self.state["prm"]:
                raise ReplayError(f"Prm[{index}] 不在参数映射中。", "unknown_prm")
            old = self.state["prm"].get(index, 0)
            value = _i32(value)
            self.touched_prm.add(index)
            self.state["prm"][index] = value
            self._record_trace(script, pc, op_name, "prm", index, old, value)
            return
        if bank == LOCAL:
            if not 0 <= index < FLAG_BITS:
                raise ReplayError(f"0x8100[{index}] 超出范围。", "unknown_flag")
            old = self.state["flags_8100"][index]
            value = 1 if value else 0
            self.touched_flags.add(index)
            self.state["flags_8100"][index] = value
            self._record_trace(script, pc, op_name, "flag_8100", index, old, value)
            return
        if bank == SYSTEM:
            if not 0 <= index < len(self.state["flags_8200"]):
                # Extend only for off-script ids; real scripts stay within scan range.
                self.state["flags_8200"].extend([0] * (index + 1 - len(self.state["flags_8200"])))
            value = 1 if value else 0
            old = self.state["flags_8200"][index]
            self.state["flags_8200"][index] = value
            if not self.probe_mode and old != value:
                self.system_writes.append({
                    "script": script, "pc": f"0x{pc:X}", "index": index,
                    "old": old, "new": value,
                })
            return
        if bank == TEMP:
            self.state["scratch"][index] = _i32(value)
            return
        if bank == A2:
            old = self.state["a2"].get(index, 0)
            self.state["a2"][index] = _i32(value)
            if not self.probe_mode and old != value:
                self.a2_writes.append({
                    "script": script, "pc": f"0x{pc:X}", "index": index,
                    "old": old, "new": value,
                })
            return
        raise ReplayError(
            f"不支持的写入目标 0x{ref:08X}（{script} @0x{pc:X}）。",
            "unsupported_write", {"script": script, "pc": f"0x{pc:X}"})

    def _read(self, ref, script, pc):
        value = self.engine._read_ref(ref, self.state, self.assumptions)
        return value

    def _read_required(self, ref, script, pc):
        value = self._read(ref, script, pc)
        if value is None:
            raise ReplayError(
                f"无法读取操作数 {_ref_formula(ref)} 的值（{script} @0x{pc:X}）。",
                "uncovered_condition",
                {"script": script, "pc": f"0x{pc:X}", "ref": _ref_formula(ref)})
        return value

    # -- control flow ----------------------------------------------------

    def _goto_script(self, dest, from_script, from_pc, from_op):
        target = self.engine.block_name(dest)
        if not target:
            raise ReplayError(f"FileJump 目标剧本不存在：{dest}",
                              "missing_script", {"script": from_script,
                                                 "pc": f"0x{from_pc:X}", "target": dest})
        if not self.probe_mode:
            if self.capture_scripts:
                wanted = self.capture_scripts
                if isinstance(wanted, (set, list, tuple, frozenset)):
                    keep = any(_same_script(target, item) for item in wanted)
                else:
                    keep = bool(wanted)
                if keep:
                    self.script_entries.setdefault(target, deepcopy(self.state))
            if self.active_map is not None:
                if not _same_script(target, self.active_map["desired_event"]):
                    raise ReplayError(
                        f"地图选择“{self.active_map['option_text']}”实际进入了 "
                        f"{target}，与预期 {self.active_map['desired_event']} 不一致；"
                        "该选项条件未满足或脚本分支未被覆盖。",
                        "map_choice_mismatch",
                        {"expected": self.active_map["desired_event"], "actual": target,
                         "node_id": self.active_map["node_id"],
                         "script": from_script, "pc": f"0x{from_pc:X}"})
                self.active_map = None
            else:
                map_node = self.engine.map_by_script.get(target.casefold())
                if map_node:
                    self.map_pre_entries.setdefault(map_node["id"], []).append({
                        "script": from_script,
                        "pc": from_pc,
                        "kind": "pre_entry",
                        "state": deepcopy(self.state),
                    })
        self.script = target
        self.pc = ENTRY
        self.pending_choices = []
        self.map_places = []
        self.call_stack = []

    def _if_target(self, tree, script, pc, yes, no):
        self.branch_count += 1
        value = self.engine._eval_tree(tree, self.state, self.assumptions)
        if value is None and RUNTIME in _tree_refs(tree):
            # The day07 ending scripts read an external 0x8000[0]. Only
            # bypass the test if both arms play a movie and immediately
            # rejoin at exactly the same PC. Never invent a runtime value.
            data = self.engine.script_data(script)
            code = data["by_pc"]
            if code[yes][0] == code[no][0] == 0x30:
                jump, join = code[yes][2], code[no][2]
                if (code[jump][0] == 0x06 and code[jump][2] == no and
                        U32.unpack_from(data["block"], jump + 1)[0] == join):
                    return join
        if value is None:
            refs = sorted({_ref_formula(ref) for ref in _tree_refs(tree)})
            detail = {
                "script": script, "pc": f"0x{pc:X}", "kind": "if",
                "formula": _tree_formula(tree), "refs": refs,
            }
            self.uncovered.append(detail)
            raise ReplayError(
                f"存在无法判定的剧本条件：{detail['formula']}（{script} @0x{pc:X}）。",
                "uncovered_condition", {**detail, "uncovered": list(self.uncovered)})
        return yes if value else no

    def _choose_menu_option(self, node, option_index, pending):
        items = node.get("items") or []
        if option_index < 0 or option_index >= len(items):
            raise ReplayError(
                f"选项序号越界：{node['id']} 只有 {len(items)} 项，收到 {option_index}。",
                "invalid_option", {"node_id": node["id"], "option_index": option_index})
        item = items[option_index]
        wanted = normalize(item.get("text", ""))
        matches = [choice for choice in pending if normalize(choice["text"]) == wanted]
        if len(matches) > 1:
            matches = [choice for choice in matches if choice["number"] == option_index] or matches
        if len(matches) != 1:
            # Paged/duplicate labels: fall back to the option number only when
            # the visible list length agrees.
            if len(pending) == len(items):
                matches = [choice for choice in pending if choice["number"] == option_index]
        if len(matches) != 1:
            raise ReplayError(
                f"无法把选项“{item.get('text', '')}”对应到 {node['id']} 的脚本 SetChoice。",
                "menu_option_mismatch",
                {"node_id": node["id"], "option_index": option_index,
                 "pending": [choice["text"] for choice in pending]})
        return matches[0]

    def _record_decision(self, node, option_index, option_text, script, pc, kind, extra=None):
        self.step += 1
        label = node_label(node)
        entry = {
            "step": self.step,
            "kind": kind,
            "node_id": node["id"],
            "node_label": label,
            "option_index": option_index,
            "option_text": option_text,
            "script": script,
            "pc": f"0x{pc:X}",
        }
        if extra:
            entry.update(extra)
        self.resolved_decisions.append(entry)
        self.after = f"选择 {label} · {option_text}"
        return entry

    def _menu_node(self, script, pc):
        node = self.engine.menu_by_key.get((script.casefold(), pc))
        if not node:
            raise ReplayError(
                f"流程图缺少该选项节点：{script} @0x{pc:X}。",
                "missing_menu_node", {"script": script, "pc": f"0x{pc:X}"})
        return node

    def _map_node(self, script):
        node = self.engine.map_by_script.get(script.casefold())
        if not node:
            raise ReplayError(
                f"流程图缺少该地图节点：{script}。",
                "missing_map_node", {"script": script})
        return node

    def _handle_show_choices(self, pc, next_pc):
        node = self._menu_node(self.script, pc)
        if self.decision_cursor >= len(self.decisions):
            self.frontier = {
                "node_id": node["id"],
                "node": node,
                "verb": "menu",
                "script": self.script,
                "pc": pc,
                "snapshots": [{
                    "script": self.script, "pc": pc, "kind": "menu",
                    "state": deepcopy(self.state),
                }],
            }
            self.finished = True
            return None
        decision = self.decisions[self.decision_cursor]
        if decision["node_id"] != node["id"]:
            # Current System.dat 0x8200 can hide start01's "prologue/skip"
            # menu (the script jumps straight to start02). The trial graph
            # may still carry the user's click on start01#0; accept only the
            # option that agrees with the forced prologue (index 0), and
            # reject "skip prologue" instead of guessing.
            if node["id"] == "1st/start02#0" and decision["node_id"] == "1st/start01#0":
                skipped = self.engine.node_by_id.get("1st/start01#0")
                items = (skipped or {}).get("items") or []
                idx = decision["option_index"]
                if idx == 0 and idx < len(items):
                    self._record_decision(
                        skipped, idx, items[idx].get("text", "从序章开始"),
                        "1st/start01", int(skipped.get("menuOffset") or 0x1BF),
                        "implicit", {
                            "implicit": True,
                            "note": "当前 System.dat 0x8200 条件下序章选择菜单被脚本跳过，强制进入序章；与所选“从序章开始”一致。",
                        })
                    self.decision_cursor += 1
                    if self.decision_cursor >= len(self.decisions):
                        self.frontier = {
                            "node_id": node["id"], "node": node, "verb": "menu",
                            "script": self.script, "pc": pc,
                            "snapshots": [{"script": self.script, "pc": pc, "kind": "menu",
                                           "state": deepcopy(self.state)}],
                        }
                        self.finished = True
                        return None
                    decision = self.decisions[self.decision_cursor]
                elif idx == 1:
                    raise ReplayError(
                        "当前 System.dat 0x8200 未解锁“跳过序章”，真实剧本会强制进入序章；"
                        "请改选「从序章开始」或关闭该选择后再生成 #017。",
                        "menu_condition_skipped",
                        {"node_id": node["id"], "skipped_node_id": decision["node_id"],
                         "script": self.script, "pc": f"0x{pc:X}"})
            if decision["node_id"] != node["id"]:
                raise ReplayError(
                    f"路径选择不完整或顺序不一致：脚本先到达 {node['id']}（{node_label(node)}），"
                    f"请先补齐该节点的选择；当前下一条决策是 {decision['node_id']}。",
                    "decision_sequence_mismatch",
                    {"reached_node_id": node["id"], "expected_node_id": decision["node_id"],
                     "script": self.script, "pc": f"0x{pc:X}"})
        choice = self._choose_menu_option(node, decision["option_index"], self.pending_choices)
        item = node["items"][decision["option_index"]]
        self._record_decision(
            node, decision["option_index"], item.get("text", choice["text"]),
            self.script, pc, "menu")
        self.decision_cursor += 1
        self.pending_choices = []
        return choice["target"]

    def _resolve_map_target(self, desired_event, map_start_pc=None):
        seen = set()
        if map_start_pc is not None:
            seen.add((self.script.casefold(), map_start_pc))
        for option in self.map_places:
            if self._probe_map_option(
                    option["target"], desired_event, 0,
                    seen=seen, state=self.state, script=self.script,
                    assumptions=self.assumptions):
                return option["target"]
        raise ReplayError(
            f"地图 {self.script} 的所有地点在当前状态下都无法进入 {desired_event}；"
            "未找到可执行的分支。",
            "map_option_unreachable",
            {"script": self.script, "desired_event": desired_event,
             "options": [option.get("text") for option in self.map_places]})

    def _probe_map_option(self, target_pc, desired_event, depth, *, seen, state,
                          script, assumptions):
        if depth > PROBE_DEPTH:
            return False
        probe = _Machine(
            self.engine, deepcopy(state), script, target_pc, [],
            assumptions=set(assumptions), probe_mode=True,
            probe_desired=desired_event)
        probe.map_places = []
        outcome = probe.run_probe()
        if not outcome:
            return False
        kind, value = outcome
        if kind == "filejump":
            return _same_script(value, desired_event)
        if kind == "mapstart":
            key = (probe.script.casefold(), value)
            if key in seen:
                return False
            seen = seen | {key}
            for option in probe.map_places:
                if self._probe_map_option(
                        option["target"], desired_event, depth + 1,
                        seen=seen, state=probe.state, script=probe.script,
                        assumptions=probe.assumptions):
                    return True
        return False

    def _handle_map_start(self, pc):
        node = self._map_node(self.script)
        if self.active_map is not None:
            target = self._resolve_map_target(self.active_map["desired_event"], pc)
            self.map_places = []
            return target
        if self.decision_cursor >= len(self.decisions):
            snapshots = [{
                "script": self.script, "pc": pc, "kind": "map_menu",
                "state": deepcopy(self.state),
            }]
            snapshots.extend(self.map_pre_entries.get(node["id"], []))
            self.frontier = {
                "node_id": node["id"],
                "node": node,
                "verb": "map",
                "script": self.script,
                "pc": pc,
                "snapshots": snapshots,
            }
            self.finished = True
            return None
        decision = self.decisions[self.decision_cursor]
        if decision["node_id"] != node["id"]:
            raise ReplayError(
                f"路径选择不完整或顺序不一致：脚本先到达 {node['id']}（{node_label(node)}），"
                f"请先补齐该节点的选择；当前下一条决策是 {decision['node_id']}。",
                "decision_sequence_mismatch",
                {"reached_node_id": node["id"], "expected_node_id": decision["node_id"],
                 "script": self.script, "pc": f"0x{pc:X}"})
        items = node.get("items") or []
        idx = decision["option_index"]
        if idx < 0 or idx >= len(items):
            raise ReplayError(
                f"地图选项序号越界：{node['id']} 只有 {len(items)} 项，收到 {idx}。",
                "invalid_option", {"node_id": node["id"], "option_index": idx})
        item = items[idx]
        desired = item.get("event")
        if not isinstance(desired, str) or not desired:
            raise ReplayError(
                f"地图选项没有可重放的剧本目标：{node['id']}[{idx}]。",
                "map_option_unreachable", {"node_id": node["id"], "option_index": idx})
        text = item.get("text", desired)
        self._record_decision(node, idx, text, self.script, pc, "map",
                              {"target_event": desired})
        self.decision_cursor += 1
        self.active_map = {
            "node_id": node["id"],
            "desired_event": desired,
            "option_text": text,
        }
        target = self._resolve_map_target(desired, pc)
        self.map_places = []
        return target

    # -- probe runner ----------------------------------------------------

    def run_probe(self):
        steps = 0
        try:
            while steps < PROBE_STEPS:
                steps += 1
                op, text, next_pc = self.engine.instruction(self.script, self.pc)
                if op == 0x0F:
                    return ("filejump", text)
                if op == 0x5A:
                    return ("mapstart", self.pc)
                if op in (0x01, 0x54):
                    return None
                if op == 0x0D:
                    return None
                self._step_simple(op, text, next_pc)
                if self.pc is None:
                    return None
        except ReplayError:
            return None
        return None

    def _step_simple(self, op, text, next_pc):
        """Execute non-probe control/state ops; return False to tell caller
        that the instruction needs special handling."""
        pc = self.pc
        script = self.script
        block = self.engine.script_data(script)["block"]
        if op == 0x06:
            self.pc = U32.unpack_from(block, pc + 1)[0]
            return True
        if op == 0x1A:
            self.call_stack.append(next_pc)
            self.pc = U32.unpack_from(block, pc + 1)[0]
            return True
        if op in (0x1B, 0x07):
            if not self.call_stack:
                if self.probe_mode:
                    self.pc = None
                    return True
                raise ReplayError("CallReturn 时调用栈为空。", "invalid_return",
                                  {"script": script, "pc": f"0x{pc:X}"})
            self.pc = self.call_stack.pop()
            return True
        if op == 0x1D:
            tree, otherwise = self.engine.if_tree(script, pc)
            self.pc = self._if_target(tree, script, pc, next_pc, otherwise)
            return True
        if op == 0x1E:
            ref, cases, fallback = self.engine.switch_table(script, pc)
            value = self._read(ref, script, pc) if ref & 0xE0000000 == TEMP else _i32(ref)
            self.branch_count += 1
            if value is None:
                detail = {"script": script, "pc": f"0x{pc:X}",
                          "formula": _ref_formula(ref)}
                self.uncovered.append(detail)
                raise ReplayError(
                    f"存在无法判定的 switch：{_ref_formula(ref)}（{script} @0x{pc:X}）。",
                    "uncovered_condition", {**detail, "uncovered": list(self.uncovered)})
            target = cases.get(_i32(value), fallback)
            if target == 0:
                raise ReplayError(
                    f"switch 目标为空（{script} @0x{pc:X}）。", "unexpected_exit",
                    {"script": script, "pc": hex(pc)})
            self.pc = target
            return True
        if op == 0x12:
            ref = U32.unpack_from(block, pc + 1)[0]
            value = block[pc + 5]
            self._write_ref(ref, value, script, pc, "FlagSet")
            self.pc = next_pc
            return True
        if op == 0x15:
            ref, value = struct.unpack_from("<Ii", block, pc + 1)
            self._write_ref(ref, value, script, pc, "PrmSet")
            self.pc = next_pc
            return True
        if op == 0x16:
            dest, src = struct.unpack_from("<II", block, pc + 1)
            value = self._read_required(src, script, pc)
            self._write_ref(dest, value, script, pc, "PrmCopy")
            self.pc = next_pc
            return True
        if op == 0x17:
            ref, delta = struct.unpack_from("<Ii", block, pc + 1)
            current = self._read_required(ref, script, pc)
            self._write_ref(ref, current + delta, script, pc, "PrmAdd")
            self.pc = next_pc
            return True
        if op == 0x53:
            target, text_ptr, number = struct.unpack_from("<IIH", block, pc + 1)
            self.pending_choices.append({
                "target": target,
                "text": _text_at(block, text_ptr),
                "number": number,
                "pc": pc,
            })
            self.pc = next_pc
            return True
        if op == 0x56:
            place, text_ptr, target = struct.unpack_from("<HII", block, pc + 1)
            self.map_places.append({
                "place": place,
                "text": _text_at(block, text_ptr),
                "target": target,
                "pc": pc,
            })
            self.pc = next_pc
            return True
        if op in (0x78, 0x79):
            # GetBgNo / GetFadeState write a visual runtime query into an A0
            # destination. In the supported scripts these only choose a
            # fade-in visual before immediately reconverging; use a normal
            # scene value (0) and record the assumption instead of guessing
            # story state.
            dest = U32.unpack_from(block, pc + 1)[0]
            self._write_ref(dest, 0, script, pc,
                            "GetBgNo" if op == 0x78 else "GetFadeState")
            self.assumptions.add("视觉查询 GetBgNo/GetFadeState 按普通场景值 0 处理（仅影响演出分支）")
            self.pc = next_pc
            return True
        # Visual/audio/wait/marker/no-op instructions.
        self.pc = next_pc
        return True

    # -- main runner -----------------------------------------------------

    def run(self):
        steps = 0
        try:
            while not self.finished and steps < MAX_STEPS:
                steps += 1
                script, pc = self.script, self.pc
                op, text, next_pc = self.engine.instruction(script, pc)
                if op == 0x0F:
                    self._goto_script(text, script, pc, "FileJump")
                    continue
                if op == 0x54:
                    target = self._handle_show_choices(pc, next_pc)
                    if self.finished:
                        break
                    self.pc = target
                    continue
                if op == 0x5A:
                    target = self._handle_map_start(pc)
                    if self.finished:
                        break
                    self.pc = target
                    continue
                if op == 0x0D:
                    raise ReplayError(
                        f"遇到无法重放的随机分支 RandJump（{script} @0x{pc:X}）。",
                        "unsupported_branch", {"script": script, "pc": f"0x{pc:X}"})
                if op == 0x01:
                    raise ReplayError(
                        f"剧本执行到 Exit，未能到达下一个决策节点（{script} @0x{pc:X}）。",
                        "unexpected_exit", {"script": script, "pc": f"0x{pc:X}"})
                if op == 0x8E:
                    raise ReplayError(
                        "该选择到达了剧本结局（Ending / 坏结局），没有可保存模板检查点的后续节点；"
                        f"无法生成 #017（{script} @0x{pc:X}）。",
                        "ending_reached", {"script": script, "pc": f"0x{pc:X}"})
                self._step_simple(op, text, next_pc)
            if not self.finished:
                raise ReplayError("剧本重放超过最大步数，可能存在循环或未覆盖分支。",
                                  "step_limit")
            if self.active_map is not None:
                raise ReplayError("地图选择尚未进入目标剧本，路径未完成。",
                                  "incomplete_map_choice")
        except ReplayError:
            raise

    # -- result ----------------------------------------------------------

    def result(self):
        frontier = self.frontier
        if not frontier:
            raise ReplayError("重放未停在可匹配的节点。", "no_frontier")
        node = frontier["node"]
        snapshots = frontier["snapshots"]
        # Public snapshot metadata + full states (states are internal until
        # synthesize chooses the one matching the template script).
        return {
            "base": self.base_info or {"template_id": "start01", "label": "start01 初始态"},
            "decisions": self.resolved_decisions,
            "frontier": {
                "node_id": node["id"],
                "node_label": node_label(node),
                "script": frontier["script"],
                "pc": frontier["pc"],
                "kind": frontier["verb"],
                "snapshots": [
                    {
                        "script": snap["script"],
                        "pc": snap["pc"],
                        "kind": snap["kind"],
                        "state": snap["state"],
                    }
                    for snap in snapshots
                ],
            },
            "state": self.state,
            "trace": self.trace,
            "touched_prm": sorted(self.touched_prm),
            "touched_flags": sorted(self.touched_flags),
            "last_source": self.last_source,
            "base_sources": self.base_sources,
            "system_writes": self.system_writes,
            "a2_writes": self.a2_writes,
            "branch_count": self.branch_count,
            "uncovered": self.uncovered,
            "assumptions": sorted(self.assumptions),
        }


def node_label(node):
    chapter = node.get("chapter") or ""
    title = node.get("title") or node.get("id") or ""
    if node.get("map"):
        title = title + " · 选择地点"
    return (chapter + " · " + title) if chapter else title
