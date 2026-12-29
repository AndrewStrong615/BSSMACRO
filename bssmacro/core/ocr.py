"""Read text off the game screen with Windows' built-in OCR.

Windows 10/11 ship an OCR engine (Windows.Media.Ocr). We reach it through
Windows PowerShell, so nothing extra has to be installed. Elsewhere, or if it
fails, :func:`read_text` returns "" and callers carry on without the text.
Starting PowerShell takes 2 to 7 s on andrew's PC, the reading itself a fraction
of one. So one stays open and reads picture after picture: with one started for
each, the quest log alone took half a minute every time (live, Dec 26). Where
that doesn't work, each read starts its own as before.

PowerShell gets "above normal" priority like our walks (see ``priority``): a
program we start is given normal priority whatever ours is, and with andrew's PC
busy (Dec 24) most reads then ran into the 20 s limit.
"""

from __future__ import annotations

import atexit
import itertools
import logging
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from .priority import ABOVE_NORMAL

log = logging.getLogger(__name__)

DONE = "-- done --"             # after the text of each picture
# With no $Path, it reads those whose names come in, until nobody sends any more.
_SCRIPT = r"""
param([string]$Path)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
$null = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
# The game is in English, whatever Windows is in.
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
if ($null -eq $eng) { $eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
function Read-Picture($Path) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
        $dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
        foreach ($line in $res.Lines) { [Console]::Out.WriteLine($line.Text) }
    } finally { $stream.Dispose() }
}
if ($Path) { Read-Picture $Path; exit }
while ($null -ne ($name = [Console]::In.ReadLine())) {
    try { Read-Picture (Join-Path $PSScriptRoot $name) } catch { }
    [Console]::Out.WriteLine("@DONE@")
    [Console]::Out.Flush()
}
""".replace("@DONE@", DONE)


def available() -> bool:
    return sys.platform == "win32"


def _command(script: Path, *rest: str) -> list[str]:
    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-InputFormat", "None",
            "-File", str(script), *rest]


def _flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) | ABOVE_NORMAL


class Reader:
    """A PowerShell that stays open. Not for two threads at once."""

    def __init__(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="bssmacro-ocr-"))
        script = self.folder / "ocr.ps1"
        script.write_text(_SCRIPT, encoding="utf-8")
        self.names = (f"{n}.png" for n in itertools.count(1))
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.process = subprocess.Popen(
            _command(script), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
            creationflags=_flags())
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        for line in self.process.stdout:
            self.lines.put(line.strip("\ufeff \r\n"))
        self.lines.put(None)            # it's gone

    def read(self, image, timeout: float) -> str:
        """Raises queue.Empty if it takes too long, OSError if it's gone."""
        end = time.monotonic() + timeout
        name = next(self.names)
        image.save(self.folder / name, compress_level=1)
        try:
            self.process.stdin.write(name + "\n")
            self.process.stdin.flush()
            out: list[str] = []
            while (line := self.lines.get(timeout=max(0.0, end - time.monotonic()))) != DONE:
                if line is None:
                    raise OSError("it stopped")
                out.append(line)
            return "\n".join(out)
        finally:
            (self.folder / name).unlink(missing_ok=True)

    def close(self) -> None:
        self.process.kill()
        self.process.wait(5)
        shutil.rmtree(self.folder, ignore_errors=True)


_reader: Reader | None = None
_broken = 0                 # times in a row that a reader stopped
_lock = threading.Lock()


def close() -> None:
    global _reader
    reader, _reader = _reader, None
    if reader is not None:
        try:
            reader.close()
        except Exception:  # noqa: BLE001 - it ends with us anyway, when nobody sends any more
            log.debug("The text reader didn't close", exc_info=True)


atexit.register(close)


def _read_once(image, timeout: float) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        png, script = Path(tmp) / "ocr.png", Path(tmp) / "ocr.ps1"
        image.save(png)
        script.write_text(_SCRIPT, encoding="utf-8")
        return subprocess.run(
            _command(script, "-Path", str(png)),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False, creationflags=_flags(), env=os.environ.copy(),
        ).stdout


def _read(image, timeout: float) -> str:
    global _reader, _broken
    if _broken < 2:
        try:
            if _reader is None:
                _reader = Reader()
            text = _reader.read(image, timeout)
            _broken = 0
            return text
        except queue.Empty:
            # Its answer would come before the next one's, so not this one again.
            close()
            _broken += 1
            raise TimeoutError(f"no text after {timeout:.0f} s") from None
        except OSError as exc:
            close()
            _broken += 1
            log.debug("The text reader stopped (%s); starting one for this read", exc)
    return _read_once(image, timeout)


def read_text(image: np.ndarray, scale: int = 3, timeout: float = 20.0) -> str:
    """The text in ``image`` (RGB), one line per row of text; "" if unreadable."""
    if not available() or image is None or image.size == 0:
        return ""
    start = time.monotonic()
    try:
        from PIL import Image

        im = Image.fromarray(np.ascontiguousarray(image[..., :3]))
        if scale > 1:   # the engine reads small game text much better enlarged
            im = im.resize((im.width * scale, im.height * scale), Image.LANCZOS)
        with _lock:
            text = _read(im, timeout)
        log.debug("Reading text took %.1f s", time.monotonic() - start)
        return text.strip()
    except Exception as exc:  # noqa: BLE001 - OCR is a nice-to-have
        log.debug("OCR failed: %s", exc)
        return ""
