"""TEMPORARY: the harmless Windows error over and over, while other threads work."""
import ctypes
import faulthandler
import json
import os
import sys
import threading
import time

faulthandler.enable(open(os.devnull, "w"), all_threads=sys.argv[1] == "all")


def deep(n):
    return json.loads(json.dumps({"a": [n]})) if n == 0 else [deep(n - 1) for _ in range(1 + n % 2)]


def busy():
    while True:
        deep(8)


for _ in range(3):
    threading.Thread(target=busy, daemon=True).start()
raise_it = ctypes.WinDLL("kernel32").RaiseException
until, n = time.time() + 40, 0
while time.time() < until:
    try:
        raise_it(0x8001010D, 0, 0, None)
    except OSError:
        n += 1
print(sys.argv[1], "lived through", n, flush=True)
os._exit(0)
