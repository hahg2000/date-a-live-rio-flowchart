"""固定键盘宏配置与单次验证脚本。

自动检查点不再使用鼠标坐标校准，而是固定向游戏发送按键序列：
    I -> L -> L -> 左方向键 -> L -> K
每个按键间隔 1 秒。

用法：
    python -B -X utf8 calibrate_checkpoint.py
    python -B -X utf8 calibrate_checkpoint.py --dry-run
"""
import argparse
from datetime import datetime
import hashlib
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / "app"
for entry in (str(ROOT), str(APP_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from build_guide import SAVES
from checkpoint_manager import (CALIBRATING_NAME, CONFIG_NAME, DEFAULT_KEY_HOLD_MS,
                                DEFAULT_KEY_INTERVAL_MS, DEFAULT_WAIT_SECONDS,
                                SAVE_KEY_SEQUENCE, TRANSFER_NAME, TRANSFER_SLOT,
                                VK_ESCAPE, CheckpointError, MacroAborted,
                                WindowsInput, file_fingerprint, load_config,
                                run_save_macro, save_config, save_header,
                                transfer_path, wait_for_transfer_update)


def write_lock(config_path):
    marker = Path(config_path).parent / CALIBRATING_NAME
    try:
        marker.write_text(f"pid={__import__('os').getpid()}\n", encoding="utf-8")
    except OSError:
        pass
    return marker


def clear_lock(marker):
    try:
        Path(marker).unlink(missing_ok=True)
    except OSError:
        pass


def print_slot_info(slot_path):
    try:
        if not slot_path.exists():
            print(f"提示：尚未找到 {slot_path}，请确认已先在游戏中手动保存一次到 #017。")
            return
        data = slot_path.read_bytes()
        header = save_header(data)
        if header["slot"] == TRANSFER_SLOT:
            print(f"已找到中转槽 {slot_path.name}：头部槽号 {header['slot']} · 保存时间 {header['saved_at']}")
        else:
            print(f"警告：{slot_path.name} 头部槽号为 {header['slot']}，不是期望的 #{TRANSFER_SLOT}。")
    except Exception as exc:  # noqa: BLE001 - status output should keep going
        print(f"提示：读取 {slot_path.name} 状态失败：{exc}")


def sequence_text():
    return " → ".join(label for label, _vk in SAVE_KEY_SEQUENCE)


def configure(args):
    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = ROOT / config_path
    slot_path = Path(args.slot_path) if args.slot_path else (Path(SAVES) / TRANSFER_NAME)
    if slot_path.name.lower() != TRANSFER_NAME.lower():
        sys.exit(f"中转槽文件必须为 {TRANSFER_NAME}（#017），收到：{slot_path.name}")
    config = load_config(config_path)
    config.update({
        "version": 3,
        "transfer_slot": TRANSFER_SLOT,
        "transfer_slot_path": str(slot_path),
        "key_interval_ms": config.get("key_interval_ms", DEFAULT_KEY_INTERVAL_MS),
        "key_hold_ms": config.get("key_hold_ms", DEFAULT_KEY_HOLD_MS),
        "auto_enabled": False,
        "calibrated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    })
    save_config(config_path, config)
    print("固定键盘宏配置已写入：", config_path)
    print(f"  中转槽：{slot_path}（期望槽号 #{TRANSFER_SLOT}）")
    print(f"  按键序列：{sequence_text()}")
    print(f"  按键间隔：{config['key_interval_ms']} ms · 按下保持：{config['key_hold_ms']} ms")
    print("  自动检查点默认关闭")
    print_slot_info(slot_path)
    print("\n下一步：运行 python -B -X utf8 calibrate_checkpoint.py --dry-run")
    print("        在 10 秒内切回游戏，验证一次键盘宏是否成功更新 Game_016.dat。")
    return 0


def dry_run(args):
    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = ROOT / config_path
    config = load_config(config_path)
    try:
        slot_path = transfer_path(config)
    except CheckpointError as exc:
        sys.exit(exc.message)
    marker = write_lock(config_path)
    try:
        window = WindowsInput()
        if not window.ok:
            print("键盘宏测试仅支持 Windows。")
            return 1
        hwnd = window.game_window()
        if not hwnd:
            print("未找到游戏窗口，请先启动游戏。")
            return 1
        interval_ms = config["key_interval_ms"]
        hold_ms = config["key_hold_ms"]
        print(f"单次测试：将向游戏发送按键 {sequence_text()}")
        print(f"按键参数：每个按键间隔 {interval_ms} ms · 按下保持 {hold_ms} ms")
        print("每一步按键前检查前台窗口与 Esc；不会移动或点击鼠标。", flush=True)
        print("请在 10 秒内切回游戏窗口并保持游戏在前台，脚本将自动执行…", flush=True)
        deadline = time.monotonic() + 10.0
        while not window.is_game_foreground():
            if window.is_key_down(VK_ESCAPE):
                print("检测到 Esc，已取消测试。")
                return 1
            if time.monotonic() > deadline:
                print("等待游戏窗口成为前台超时，已取消测试。")
                return 1
            time.sleep(0.05)
        print("已检测到游戏在前台，等待 1 秒后开始执行…", flush=True)
        time.sleep(1.0)
        if window.is_key_down(VK_ESCAPE):
            print("检测到 Esc，已取消测试。")
            return 1
        if not window.is_game_foreground():
            print("等待期间游戏失去前台焦点，已取消测试。")
            return 1

        before = file_fingerprint(slot_path)

        def on_step(kind, step):
            if kind != "key":
                return
            print(f"  [{step['index']}/{step['total']}] 已点击 {step['key']}"
                  f"（VK 0x{step['vk']:02X}）", flush=True)

        try:
            run_save_macro(window, config, sleep=time.sleep, on_step=on_step)
        except MacroAborted as exc:
            print("键盘宏已中止：", exc.message)
            return 1
        except CheckpointError as exc:
            print("键盘宏失败：", exc.message)
            return 1

        timeout = float(config.get("wait_seconds", DEFAULT_WAIT_SECONDS))
        print(f"等待 {slot_path.name} 更新（最多 {timeout:g} 秒）…", flush=True)
        data, failure, observed = wait_for_transfer_update(slot_path, before, timeout)
        if data is None:
            if failure == "unchanged":
                print(f"失败：{slot_path.name} 在 {timeout:g} 秒内没有更新。"
                      "请确认游戏当前位于可保存界面，且按键序列正确。")
            elif failure == "slot":
                print(f"失败：{slot_path.name} 已更新，但头部槽号为 {observed}，"
                      f"不是期望的 #{TRANSFER_SLOT}。")
            else:
                print(f"失败：{slot_path.name} 已变化，但未稳定为合法的 HADP 存档。")
            return 1
        header = save_header(data)
        digest = hashlib.sha256(data).hexdigest()
        try:
            mtime = datetime.fromtimestamp(slot_path.stat().st_mtime).isoformat(" ", timespec="seconds")
        except OSError:
            mtime = "未知"
        print(f"成功：{slot_path.name} 已更新 · mtime {mtime} · 大小 {len(data)} · "
              f"头部槽号 0x0C = {header['slot']} · 保存时间 {header['saved_at'] or '未知'} · "
              f"sha256 {digest[:12]}…")
        print(f"单次测试写入 #{TRANSFER_SLOT} 成功。")
        return 0
    finally:
        clear_lock(marker)


def main():
    parser = argparse.ArgumentParser(description="配置并测试自动检查点固定键盘宏")
    parser.add_argument("--slot-path", help=f"中转槽路径（默认存档目录下的 {TRANSFER_NAME}）")
    parser.add_argument("--config", default=CONFIG_NAME, help=f"配置文件路径（默认 {CONFIG_NAME}）")
    parser.add_argument("--dry-run", action="store_true", help="发送一次固定键盘宏并验证 Game_016.dat 更新")
    args = parser.parse_args()
    try:
        return dry_run(args) if args.dry_run else configure(args)
    except KeyboardInterrupt:
        print("\n已取消。")
        return 1


if __name__ == "__main__":
    sys.exit(main())
