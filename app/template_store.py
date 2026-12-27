"""Read-only reader for node copies archived by save_assistant.py.

save_assistant.py stores user-archived node copies in
``存档副本/节点存档.sqlite3`` (table ``copies``).  The copies can come from any
ordinary save slot Game_000..016.dat, so their HADP header slot is not
necessarily #017.  This module only opens the database in read-only URI mode;
it never creates, migrates, updates or deletes anything in the vault.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import hashlib
import sqlite3
from pathlib import Path

from save_metadata import SIZE as SAVE_SIZE

COPY_ID_PREFIX = "copy:"
VAULT_DIR = "存档副本"
VAULT_NAME = "节点存档.sqlite3"


class TemplateStoreError(Exception):
    pass


def default_vault_path(root):
    return Path(root) / VAULT_DIR / VAULT_NAME


def _connect_readonly(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=2.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _captured_at(created):
    if isinstance(created, bool) or not isinstance(created, (int, float)):
        return ""
    try:
        return datetime.fromtimestamp(created / 1000).astimezone().isoformat(
            timespec="seconds")
    except (OSError, OverflowError, ValueError):
        return ""


def list_node_copies(vault_path):
    """Return archived node copies as template entries, newest first.

    Missing or unreadable vaults simply yield an empty list; only explicit
    ``kind = 'node'`` copies are templates (automatic rollback backups are not).
    """
    path = Path(vault_path)
    if not path.is_file():
        return []
    try:
        with closing(_connect_readonly(path)) as db:
            rows = db.execute(
                "SELECT id, node, name, modified, digest, length(content) AS size, "
                "note, kind, created FROM copies WHERE kind = 'node' ORDER BY id DESC"
            ).fetchall()
    except (OSError, sqlite3.Error):
        return []
    entries = []
    for row in rows:
        copy_id = row["id"]
        node = row["node"]
        name = row["name"]
        digest = row["digest"]
        if (isinstance(copy_id, bool) or not isinstance(copy_id, int)
                or not isinstance(node, str) or not node.strip()
                or not isinstance(name, str) or not name.strip()
                or not isinstance(digest, str) or len(digest) != 64
                or row["size"] != SAVE_SIZE):
            continue
        note = row["note"] if isinstance(row["note"], str) else ""
        entries.append({
            "id": f"{COPY_ID_PREFIX}{copy_id}",
            "copy_id": copy_id,
            "file": name,
            "target_id": node.strip(),
            "node_id": node.strip(),
            "saved_at": "",
            "captured_at": _captured_at(row["created"]),
            "source": "save_assistant",
            "type": "copy",
            "label": "",
            "note": note.strip(),
            "copy_digest": digest,
        })
    return entries


def copy_id_of(entry):
    if not isinstance(entry, dict):
        return None
    if entry.get("source") == "save_assistant" and isinstance(
            entry.get("copy_id"), int) and not isinstance(entry.get("copy_id"), bool):
        return entry["copy_id"]
    raw = entry.get("id")
    if isinstance(raw, str) and raw.startswith(COPY_ID_PREFIX):
        tail = raw[len(COPY_ID_PREFIX):]
        if tail.isdigit():
            return int(tail)
    return None


def read_copy(vault_path, entry):
    """Read and verify one archived copy without modifying the vault."""
    copy_id = copy_id_of(entry)
    if copy_id is None:
        raise TemplateStoreError("不是有效的存档助手节点副本记录。")
    path = Path(vault_path)
    if not path.is_file():
        raise TemplateStoreError("找不到存档助手节点副本数据库（存档副本/节点存档.sqlite3）。")
    try:
        with closing(_connect_readonly(path)) as db:
            row = db.execute(
                "SELECT id, node, name, digest, kind, content FROM copies WHERE id = ?",
                (copy_id,),
            ).fetchone()
    except (OSError, sqlite3.Error) as exc:
        raise TemplateStoreError(f"读取存档助手节点副本失败：{exc}") from exc
    if row is None or row["kind"] != "node":
        raise TemplateStoreError(f"找不到存档助手节点副本 #{copy_id}。")
    content = bytes(row["content"] or b"")
    digest = hashlib.sha256(content).hexdigest()
    if len(content) != SAVE_SIZE:
        raise TemplateStoreError(
            f"存档助手节点副本 #{copy_id} 大小异常（{len(content)} 字节）。")
    if row["digest"] != digest:
        raise TemplateStoreError(f"存档助手节点副本 #{copy_id} 校验和不一致，已拒绝使用。")
    expected_node = entry.get("target_id") or entry.get("node_id")
    if expected_node and row["node"] != expected_node:
        raise TemplateStoreError(f"存档助手节点副本 #{copy_id} 的节点索引已变化，请刷新模板列表。")
    expected_name = entry.get("file")
    if expected_name and row["name"] != expected_name:
        raise TemplateStoreError(f"存档助手节点副本 #{copy_id} 的槽位文件名已变化，请刷新模板列表。")
    expected_digest = entry.get("copy_digest")
    if expected_digest and expected_digest != digest:
        raise TemplateStoreError(f"存档助手节点副本 #{copy_id} 内容已变化，请刷新模板列表。")
    return {
        "id": copy_id,
        "node": row["node"],
        "name": row["name"],
        "digest": digest,
        "content": content,
    }
