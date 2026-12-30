# Packs Honeywise Macro and everything it needs into dist/Honeywise Macro (PyInstaller, on Windows):
#   pip install -r requirements.txt -r packaging/requirements.txt
#   pyinstaller --noconfirm packaging/bssmacro.spec
# A folder rather than one big .exe: it opens faster, and virus scanners trust it more.
import re
import shutil
from importlib import metadata
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct,
    VSVersionInfo)

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'__version__ = "(.+?)"', (ROOT / "bssmacro/__init__.py").read_text())[1]
numbers = tuple(int(n) for n in (VERSION.split(".") + ["0"] * 4)[:4])

# The licences of everything in the package, as they ask for.
licences = Path(workpath) / "licences"
shutil.rmtree(licences, ignore_errors=True)
licences.mkdir(parents=True)
for dist in metadata.distributions():
    for file in dist.files or ():
        if re.match(r"(licen[sc]e|copying|notice|authors|third)", file.name, re.I) \
                and ".dist-info" in str(file) and dist.locate_file(file).is_file():
            shutil.copyfile(dist.locate_file(file), licences / f"{dist.name} - {file.name}.txt")

a = Analysis(
    [str(ROOT / "packaging/start.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / part), part) for part in (
        "bssmacro/builtin_routes", "bssmacro/builtin_patterns", "bssmacro/core/pictures", "bssmacro/gui/fonts",
        "bssmacro/models", "bssmacro/web", "data/templates")]
    + [(str(ROOT / "bssmacro/gui/opening.bmp"), "bssmacro/gui")]
    + [(str(ROOT / name), ".") for name in ("LICENSE", "NOTICE.md")]
    + [(str(licences), "licences")],
    binaries=collect_dynamic_libs("onnxruntime"),
    hiddenimports=collect_submodules("bssmacro") + collect_submodules("mss")
    + ["pynput.keyboard._win32", "pynput.mouse._win32"],
    excludes=["tkinter", "pytest", "matplotlib", "IPython"],
)
# Qt draws the window without OpenGL, and the macro plays no video files.
a.binaries = [b for b in a.binaries
              if not re.search(r"opengl32sw|opencv_videoio_ffmpeg", b[0], re.I)]

exe = EXE(
    PYZ(a.pure), a.scripts, exclude_binaries=True, name="Honeywise Macro", console=False, upx=False,
    icon=str(ROOT / "packaging/bssmacro.ico"),
    version=VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "Honeywise Macro"),
            StringStruct("FileDescription", "Honeywise Macro"),
            StringStruct("FileVersion", VERSION),
            StringStruct("LegalCopyright", "GNU General Public License v3.0"),
            StringStruct("OriginalFilename", "Honeywise Macro.exe"),
            StringStruct("ProductName", "Honeywise Macro"),
            StringStruct("ProductVersion", VERSION)])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])])]),
)
COLLECT(exe, a.binaries, a.datas, name="Honeywise Macro", upx=False)
