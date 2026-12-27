"""Build both GitHub attachments from source, never from a player directory."""
import argparse
import hashlib
from importlib.metadata import distribution
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED

from build_guide import APP_DIR, ROOT, WEB_DIR, build_guide_index, render_guide
from desktop import VERSION
from story_index import write_atomic


INDEX = APP_DIR / "portable_index.json"
INDEX_SOURCES = (
    "build_guide.py", "conditions.py", "early_rules.py", "ending_rules.py", "prm_map.json",
    "round_gates.py", "save_metadata.py", "state_replay.py", "story_history.py",
    "story_index.py", "stsc.py", "transition_dag.py",
)


def index_digest():
    # Normalize checkout line endings. CSS, JS and templates are always read fresh.
    digest = hashlib.sha256()
    for name in INDEX_SOURCES:
        digest.update((APP_DIR / name).read_text(encoding="utf-8").encode("utf-8"))
    return digest.hexdigest()


def read_index():
    snapshot = json.loads(INDEX.read_text(encoding="utf-8"))
    if snapshot["generator"] != index_digest():
        raise ValueError("离线索引已过期，请在装有游戏的电脑运行 python app/package_windows.py --refresh-index")
    index = snapshot["index"]
    if set(index) != {"nodes", "params", "transitionDag", "roundGates", "endingRules"} or not index["nodes"]:
        raise ValueError("离线索引字段异常，停止打包。")
    return index


def bundled_files():
    yield APP_DIR / "prm_map.json", "app"
    # Include only the two templates and the named assets they reference.
    assets = {"guide.template", "assistant.html"}
    for template in sorted(assets):
        content = (WEB_DIR / template).read_text(encoding="utf-8")
        assets.update(re.findall(r"/\*([a-z_]+\.(?:css|js))\*/", content))
    for name in sorted(assets):
        yield WEB_DIR / name, "app/web"


def tcl_tk_license(python):
    # Windows CPython ships Tk 8 scripts on disk. Tcl/Tk 9 embeds two
    # distinct notices with the scripts in the DLLs' ZIP files.
    for path in (python / "tcl").glob("tk*/license.terms"):
        return path.read_bytes()
    notices = []
    for name, pattern in (("tcl", "tcl[0-9][0-9].dll"), ("tk", "tcl[0-9]tk[0-9][0-9].dll")):
        dll, = (python / "DLLs").glob(pattern)
        with ZipFile(dll) as archive:
            notices.append(archive.read(f"{name}_library/license.terms"))
    return b"\r\n\r\n".join(notices)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh-index", action="store_true", help="仅从本机中文版剧本更新公开离线索引")
    mode.add_argument("--from-index", action="store_true", help="使用仓库索引构建至 output/ci，无需安装游戏")
    options = parser.parse_args()
    if options.refresh_index:
        snapshot = dict(generator=index_digest(), index=build_guide_index()[0])
        content = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
        write_atomic(INDEX, (content + "\n").encode("utf-8"))
        print(f"已更新 {INDEX}，共 {len(snapshot['index']['nodes'])} 个节点。")
        return
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64") or sys.maxsize < 2**32:
        sys.exit("请使用 Windows x64 和 64 位 Python 构建。")
    work = ROOT / "output/exe-build"
    release = ROOT / "output" / ("ci" if options.from_index else "v" + VERSION)
    work.mkdir(parents=True, exist_ok=True)
    release.mkdir(parents=True, exist_ok=True)
    html = release / "DALGuide-Offline.html"
    archive = release / "DALGuide-Windows-x64.zip"
    page = render_guide(read_index() if options.from_index else build_guide_index()[0])
    if ('"saves":[]' not in page or '"previewScript":null' not in page or
            any(text in page for text in ('"session":', "127.0.0.1:", "app/saves.js", '"slotNumber":'))):
        raise ValueError("离线版含本机数据或服务地址，停止打包。")
    write_atomic(html, page.encode("utf-8"))
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--noupx", "--onefile",
            "--windowed", "--name", "DALGuide", "--log-level", "WARN",
            "--specpath", str(work), "--workpath", str(work / "build"), "--distpath", str(work / "dist")]
    for path, dest in bundled_files():
        args.extend(["--add-data", f"{path}:{dest}"])
    subprocess.run([*args, str(APP_DIR / "desktop.py")], cwd=ROOT, check=True)
    python = Path(sys.base_prefix)
    dist = distribution("pyinstaller")
    license_file = next(p for p in dist.files if str(p).endswith("licenses/COPYING.txt"))
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
        z.write(work / "dist/DALGuide.exe", "DALGuide.exe")
        z.write(ROOT / "docs/Windows使用说明.txt", "使用说明.txt")
        z.write(python / "LICENSE.txt", "licenses/Python.txt")
        z.writestr("licenses/Tcl-Tk.txt", tcl_tk_license(python))
        z.write(dist.locate_file(license_file), "licenses/PyInstaller.txt")
    for output in (html, archive):
        print(output.name, output.stat().st_size, hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
