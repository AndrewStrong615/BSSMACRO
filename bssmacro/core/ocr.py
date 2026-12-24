"""Read text off the game screen with Windows' built-in OCR.

Windows 10/11 ship an OCR engine (Windows.Media.Ocr). We reach it through
Windows PowerShell, so nothing extra has to be installed. Elsewhere, or if it
fails, :func:`read_text` returns "" and callers carry on without the text.
A read takes about 2.5 s, so use it for one-off reads (an announcement after
using a field booster, the quest log), not every frame.

PowerShell gets "above normal" priority like our walks (see ``priority``): a
program we start is given normal priority whatever ours is, and with andrew's PC
busy (Dec 24) most reads then ran into the 20 s limit.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from .priority import ABOVE_NORMAL

log = logging.getLogger(__name__)

_SCRIPT = r"""
param([string]$Path)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
foreach ($line in $res.Lines) { $line.Text }
"""


def available() -> bool:
    return sys.platform == "win32"


def read_text(image: np.ndarray, scale: int = 3, timeout: float = 20.0) -> str:
    """The text in ``image`` (RGB), one line per row of text; "" if unreadable."""
    if not available() or image is None or image.size == 0:
        return ""
    start = time.monotonic()
    try:
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "ocr.png"
            script = Path(tmp) / "ocr.ps1"
            im = Image.fromarray(np.ascontiguousarray(image[..., :3]))
            if scale > 1:   # the engine reads small game text much better enlarged
                im = im.resize((im.width * scale, im.height * scale), Image.LANCZOS)
            im.save(png)
            script.write_text(_SCRIPT, encoding="utf-8")
            out = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", str(script), "-Path", str(png)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | ABOVE_NORMAL,
                env=os.environ.copy(),
            )
        log.debug("Reading text took %.1f s", time.monotonic() - start)
        return out.stdout.strip()
    except Exception as exc:  # noqa: BLE001 - OCR is a nice-to-have
        log.debug("OCR failed: %s", exc)
        return ""
