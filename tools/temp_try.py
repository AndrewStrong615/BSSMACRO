"""TEMPORARY: the harmless Windows error over and over, while other threads work, start and end."""
import ctypes
import faulthandler
import os
import sys
import threading
import time

faulthandler.enable(open(os.devnull, "w"), all_threads=sys.argv[1] == "all")
sys.setswitchinterval(1e-5)


def deep(n):
    return n and [deep(n - 1) for _ in range(1 + n % 2)]


def busy():
    while True:
        exec("def f(n):\n return n and [f(n-1) for _ in (1, 2)]\nf(6)", {})
        deep(10)


def coming_and_going():
    while True:
        t = threading.Thread(target=deep, args=(6,), daemon=True)
        t.start()
        t.join()


for work in (busy, busy, coming_and_going):
    threading.Thread(target=work, daemon=True).start()
raise_it = ctypes.WinDLL("kernel32").RaiseException
until, n, said = time.time() + 60, 0, 0
while time.time() < until:
    try:
        raise_it(0x8001010D, 0, 0, None)
    except OSError:
        n += 1
    if n >= said + 500:
        said = n
        print(n, end=" ", flush=True)
print("\n", sys.argv[1], "lived through", n, flush=True)
os._exit(0)
