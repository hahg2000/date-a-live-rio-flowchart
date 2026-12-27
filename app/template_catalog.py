"""Match the exact bytes being archived. No exported snapshots or live probe."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from build_guide import ROOT, load_story
from save_metadata import SIZE
from state_replay import ReplayEngine, ReplayError
from story_index import clean_preview, normalize
from stsc import instructions
from watch_saves import ordinary_record, load_addresses, load_key


class TemplateCatalog:
    def __init__(self, root=ROOT, *, key=None):
        self.root = Path(root)
        self.story, nodes, *_ = load_story()
        self.addresses = load_addresses(self.story.conditions.parameters)
        self.key = load_key() if key is None else key
        self.engine = ReplayEngine(self.story.blocks, nodes, self.addresses)
        self.nodes = {n["id"]: dict(id=n["id"], game=n["game"], chapter=n["chapter"],
                      title=n["title"], kind="map" if n["map"] else
                      "scene" if n.get("scene") else "menu", offset=n.get("menuOffset"),
                      options=[i["text"] for i in n["items"]]) for n in nodes}
        self.identify = lru_cache(maxsize=384)(self._identify)

    def _next_decision(self, record, pc):
        """Accept only a proven menu or a direct map entrance. Never borrow
        the current System.dat to guess the state of an earlier save."""
        machine = self.engine.create_machine(base={**record, "pc": pc})
        machine.state["flags_8200"] = [None] * (self.story.conditions.max_system + 1)
        try:
            machine.run()
        except ReplayError:
            return None
        if machine.assumptions:
            return None
        frontier = machine.frontier
        for snap in frontier["snapshots"]:
            if snap["script"].casefold() != record["script"].casefold():
                continue
            state = snap["state"]
            if (all(state["prm"][int(i)] == v for i, v in record["prm"].items())
                    and state["flags_8100"][:len(record["flags_8100"])] == record["flags_8100"]):
                return frontier["node_id"]
        return None

    def _identify(self, name, content):
        try:
            record = ordinary_record(name, content, 0, self.key, self.addresses,
                                     self.story.conditions.max_local)
        except ValueError:
            return dict(script="", preview="", target=None, candidates=[], method="存档数据校验失败")
        path = self.engine.block_name(record["script"])
        row = self.story.match(record)
        target, reason = None, row["method"]
        same = self.story.by_path.get(path, [])
        candidates = [n["id"] for n in same]
        kind, text = clean_preview(record["preview"])
        offset = row.get("lineOffset")
        if row["confidence"] == "高" and row["nodeId"] in candidates:
            target = row["nodeId"]
        if offset and path:
            # StoryIndex also finds approximate substrings. Only a unique,
            # complete line can prove the next menu, including double menus.
            line = next((line for pc, line in self.story.dialogue(path)[0]
                         if pc == int(offset, 16)), None)
            if line and line == row["hit"] and normalize(text).endswith(line):
                decision = self._next_decision(record, int(offset, 16))
                if decision:
                    target = decision
                    reason = "台词重放至地图入口" if self.nodes[target]["kind"] == "map" else "台词重放至菜单"
            if not target:
                # A line after the last menu cannot prove an earlier choice.
                candidates = [n["id"] for n in same if n.get("scene") or
                              n.get("menuOffset", 0) > int(offset, 16)]
        if target:
            candidates = [target]
        elif path and kind == "line" and not candidates:
            # Only direct FileJump predecessors are eligible for manual
            # map review. A nearby event or a later FileJump chain is not.
            jumps = {t.casefold() for _, op, t in instructions(self.story.blocks[path]) if op == 0x0F}
            candidates = [n["id"] for p, n in self.engine.map_by_script.items() if p in jumps]
        return dict(script=record["script"], preview=record["preview"], method=reason,
                    target=target, candidates=candidates, lineOffset=offset)

    def checkpoints(self):
        """Inspect legacy archives without starting the live service."""
        index = self.root / "checkpoints.json"
        if not index.exists():
            return []
        base = (self.root / "checkpoints").resolve()
        result = []
        try:
            entries = json.loads(index.read_text(encoding="utf-8-sig"))
            if isinstance(entries, dict):
                entries = entries.get("checkpoints")
            if not isinstance(entries, list):
                raise ValueError
        except (OSError, ValueError):
            return [dict(kind="checkpoint", valid=False, name=index.name, method="检查点索引读取失败")]
        for e in entries:
            if not isinstance(e, dict):
                continue
            node = e.get("target_id") or e.get("node_id")
            name = e.get("file")
            item = dict(kind="checkpoint", id=node, name=name, savedAt=e.get("saved_at"),
                        valid=False, method="检查点校验失败")
            result.append(item)
            if (not isinstance(name, str) or Path(name).name != name or not name.endswith(".dat")
                    or name.startswith("_last_") or not isinstance(node, str)
                    or node not in self.nodes or not e.get("id") or e.get("node_id") not in (node, "", None)):
                continue
            try:
                path = (base / name).resolve()
                if path.parent != base or path.name != name or path.stat().st_size != SIZE:
                    continue
                raw = path.read_bytes()
            except OSError:
                continue
            if e.get("save_sha256") and hashlib.sha256(raw).hexdigest() != e["save_sha256"]:
                continue
            hit = self.identify("Game_016.dat", raw)
            item.update(hit, valid=hit["target"] == node)
        return result
