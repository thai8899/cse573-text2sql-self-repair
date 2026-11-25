#!/usr/bin/env python3
"""Check the Python environment and Spider layout without loading any model.

Usage:
    python scripts/check_setup.py
"""

import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ok = True


def report(passed, message):
    global ok
    ok = ok and passed
    print(f"[{'ok' if passed else 'MISSING'}] {message}")


print(f"Python {sys.version.split()[0]} at {sys.executable}")
report(sys.version_info[:2] >= (3, 10), "Python >= 3.10")

for module in ("torch", "transformers", "accelerate", "sentencepiece", "sqlglot"):
    try:
        mod = importlib.import_module(module)
        report(True, f"{module} {getattr(mod, '__version__', '')}")
    except Exception as exc:  # noqa: BLE001
        report(False, f"{module} ({exc})")

try:
    import torch
    cuda = torch.cuda.is_available()
    name = torch.cuda.get_device_name(0) if cuda else "none"
    report(cuda, f"CUDA available: {cuda} (device: {name})")
except Exception:  # noqa: BLE001
    pass

spider = ROOT / "spider"
for rel in ("dev.json", "tables.json", "database/concert_singer/concert_singer.sqlite"):
    report((spider / rel).exists(), f"spider/{rel}")

dev = spider / "dev.json"
if dev.exists():
    n = len(json.loads(dev.read_text()))
    report(n == 1034, f"spider/dev.json contains {n} questions (expected 1034)")

print()
print("Setup looks complete." if ok else "Some checks failed; see README 'Installation' and 'Spider setup'.")
sys.exit(0 if ok else 1)
