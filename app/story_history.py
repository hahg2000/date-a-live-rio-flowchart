"""Offline visibility hints for the verified PC script. Never modify save evidence."""
from collections import defaultdict

from stsc import U32, instructions, parse_if


def branch_ranges(block, items):
    """Accept simple menus whose answers jump to one verified common continuation."""
    seq = list(instructions(block))
    starts = [U32.unpack_from(block, p+1)[0] for p, op, _ in seq if op == 0x53]
    menus = [p for p, op, _ in seq if op == 0x54]
    if (len(menus) != 1 or len(starts) != len(items) or len(starts) < 2
            or starts != sorted(set(starts)) or starts[0] != menus[0]+2):
        return  # Paged, reordered and nested menus need separate evidence.
    ops = {p: op for p, op, _ in seq}
    if not all(ops.get(p-5) == 0x06 for p in starts[1:]):
        return
    joins = {U32.unpack_from(block, p-4)[0] for p in starts[1:]}
    if len(joins) != 1:
        return
    end = joins.pop()
    if end not in ops or end <= starts[-1]:
        return
    # Refuse cross-branch jumps and alternate entries into a branch interior.
    spans = list(zip(starts, starts[1:]+[end]))
    for p, op, _ in seq:
        if op in (0x0D, 0x1E):
            return
        if op not in (0x06, 0x1A, 0x1D):
            continue
        dest = parse_if(block, p)[1] if op == 0x1D else U32.unpack_from(block, p+1)[0]
        for lo, hi in spans:
            if lo <= dest < hi and not lo <= p < hi and not (p < menus[0] and dest == lo):
                return
    for item, (lo, hi) in zip(items, spans):
        yield item, lo, hi


def annotate_history(nodes, blocks):
    """Only positive SetFlag writes count. Shared checks and resets prove nothing."""
    writers = defaultdict(list)
    for path, block in blocks.items():
        for p, op, _ in instructions(block):
            if op == 0x12 and block[p+4:p+6] == b'\x82\x01':
                writers[U32.unpack_from(block, p+1)[0] & 0xffffff].append((path, p))
    flags = defaultdict(dict)
    for bit, writes in writers.items():
        if len({path for path, _ in writes}) == 1:
            flags[writes[0][0]][bit] = [pos for _, pos in writes]

    entries = defaultdict(list)
    for node in nodes:
        path = node["id"].split("#")[0]
        if node["map"]:
            for item in node["items"]:
                entries[item["event"]].append((node, item))
        elif not node.get("scene"):
            for item, lo, hi in branch_ranges(blocks[path], node["items"]):
                item["branchRange"] = [lo, hi]
                bits = [bit for bit, pcs in flags[path].items() if all(lo <= p < hi for p in pcs)]
                if bits:
                    item["branchFlags"] = bits

    # The nig_* scripts dispatch on Prm[10]. A daily bit cannot tell two
    # locations on the same day apart. Other reused events include 6/30 replays.
    side_days = {**{bit: (bit-31) % 5 + 1 for bit in range(31, 46)},
                 46: 1, 47: 3, 48: 4, 115: 1, 116: 4,
                 **{bit: (bit-49) % 5 + 1 for bit in range(49, 59)}}
    for path, places in entries.items():
        for bit in flags[path]:
            matches = places
            if path.startswith("1st/nig_"):
                day = side_days.get(bit)
                matches = [(n, v) for n, v in places if n["id"].startswith(f"1st/day0{day}_mp")]
            if len(matches) == 1:
                matches[0][1].setdefault("eventFlags", []).append(bit)
