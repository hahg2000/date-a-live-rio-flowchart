"""PC CHN STSC v7 instruction boundaries and condition trees."""
import operator
import struct

TEMP, PRM, LOCAL, SYSTEM = 0xA0000000, 0xA1000000, 0x81000000, 0x82000000
RUNTIME, A2 = 0x80000000, 0xA2000000
COMPARE = {"==": operator.eq, "!=": operator.ne, "<=": operator.le,
           "<": operator.lt, ">=": operator.ge, ">": operator.gt}

# Parameter sizes in bytes (hex digits) for the PC version 7 instruction set.
# Verified against DALTools 4d4766a, STSCInstructions.DALRR.cs. '-' is unknown.
_WIDTHS = (
    "0000-440---51044"  # 00
    "--5--888--40-00-"  # 10
    "904000000000000-"  # 20
    "73632-8060000000"  # 30
    "1563241000000004"  # 40
    "a01a11a518000811"  # 50
    "7893889292373154"  # 60
    "b022--c1446a5a15"  # 70
    "a18a025c34651013"  # 80 (0x8D is a zero-argument map marker in PC scripts)
    "331"               # 90
)
U32 = struct.Struct("<I")
U16 = struct.Struct("<H")


def instructions(block):
    """Walk instruction boundaries, resolving text and file jump destinations."""
    if block[:4] != b"STSC" or U32.unpack_from(block, 8)[0] != 7 or block[60] != 14:
        raise ValueError("无法识别中文版剧本")
    pos, end = 60, U32.unpack_from(block, 61)[0]
    if not pos < end <= len(block):
        raise ValueError("剧本范围无效")
    while pos < end:
        op = block[pos]
        if op >= len(_WIDTHS) or _WIDTHS[op] == "-":
            raise ValueError("未知剧本指令")
        size = 1 + int(_WIDTHS[op], 16)
        if op == 0x0D:  # RandJump
            size = 2 + 4 * block[pos + 1]
        elif op == 0x1D:  # if
            size = 7 + 9 * U16.unpack_from(block, pos + 1)[0]
        elif op == 0x1E:  # switch
            count = U16.unpack_from(block, pos + 5)[0]
            size = 7 + 8 * (count & 0x7FF if count & 0x8000 else count)
        if pos + size > end:
            raise ValueError("剧本指令不完整")
        text = ""
        if op in (0x0F, 0x50, 0x53):  # FileJump, Mes, SetChoice
            ptr = U32.unpack_from(block, pos + (1 if op == 0x0F else 5))[0]
            if ptr:
                if not end <= ptr < len(block):
                    raise ValueError("剧本文本位置无效")
                text = block[ptr:block.index(0, ptr)].decode("utf-8")
        yield pos, op, text
        pos += size


# PC CHN v7 if evaluator (jump table 0x4827CC). Cases 2..5 return
# false on jge, jg, jle, jl respectively, comparing left against right.
OPERATORS = ("==", "!=", "<", "<=", ">", ">=", "&&", "||")


def parse_switch(block, pc):
    """PC CHN 0x1E (0x484660). First match wins, the high bit makes
    the last row unconditional. Without it a miss falls through."""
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
    return ref, cases, fallback


def iter_refs(tree):
    if isinstance(tree, int):
        yield tree
    else:
        yield from iter_refs(tree[1])
        yield from iter_refs(tree[2])


def parse_if(block, pos):
    """Return a nested (op, left, right) tree, and the PC for the false branch."""
    count, otherwise = struct.unpack_from("<HI", block, pos + 1)
    if block[pos] != 0x1D or not count or pos + 7 + 9 * count > len(block):
        raise ValueError(f"无效 if 指令 @{pos:#x}")
    # References are one-based, and children follow their parent in preorder.
    nodes = {}
    for i in range(count, 0, -1):
        offset = pos + 7 + 9 * (i - 1)
        if block[offset] == 0x80:
            nodes[i] = U32.unpack_from(block, offset + 1)[0]
        else:
            op, left, right = struct.unpack_from("<IxHH", block, offset)
            if op >= len(OPERATORS) or left == right or left not in nodes or right not in nodes:
                raise ValueError(f"无效 if 子节点 @{offset:#x}")
            nodes[i] = (OPERATORS[op], nodes.pop(left), nodes.pop(right))
    if len(nodes) != 1 or isinstance(nodes[1], int):
        raise ValueError(f"无效 if 根节点 @{pos:#x}")
    return nodes[1], otherwise
