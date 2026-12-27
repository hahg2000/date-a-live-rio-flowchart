"""Build both GitHub attachments from source, never from a player directory."""
import hashlib
from importlib.metadata import distribution
from pathlib import Path
import platform
import re
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED

from build_guide import APP_DIR, ROOT, WEB_DIR, prepare_guide
from desktop import VERSION
from story_index import write_atomic


def bundled_files():
    yield APP_DIR / "prm_map.json", "app"
    # Include only the two templates and the named assets they reference.
    assets = {"guide.template", "assistant.html"}
    for template in sorted(assets):
        content = (WEB_DIR / template).read_text(encoding="utf-8")
        assets.update(re.findall(r"/\*([a-z_]+\.(?:css|js))\*/", content))
    for name in sorted(assets):
        yield WEB_DIR / name, "app/web"


def main():
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64") or sys.maxsize < 2**32:
        sys.exit("请使用 Windows x64 和 64 位 Python 构建。")
    work = ROOT / "output/exe-build"
    release = ROOT / "output" / ("v" + VERSION)
    work.mkdir(parents=True, exist_ok=True)
    release.mkdir(parents=True, exist_ok=True)
    html = release / "DALGuide-Offline.html"
    archive = release / "DALGuide-Windows-x64.zip"
    page = prepare_guide(portable=True)[0]
    if '"saves":[]' not in page or '"previewScript":null' not in page or "127.0.0.1:" in page:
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
        z.write(python / "tcl/tk8.6/license.terms", "licenses/Tcl-Tk.txt")
        z.write(dist.locate_file(license_file), "licenses/PyInstaller.txt")
    for output in (html, archive):
        print(output.name, output.stat().st_size, hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
