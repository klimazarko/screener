"""Установка фонового бота и расчёта на macOS. Запускать из .venv."""
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

root = Path(__file__).absolute().parent.parent
agents = Path.home() / "Library" / "LaunchAgents"
logs = root / "logs"
agents.mkdir(parents=True, exist_ok=True)
logs.mkdir(exist_ok=True)
domain = f"gui/{os.getuid()}"
jobs = {
    "com.algo-screener.telegram-bot": ["--telegram-bot"],
    "com.algo-screener.daily-scan": ["--telegram-scan", "--market-hours"],
}

for label, args in jobs.items():
    if "--scan-only" in sys.argv and not label.endswith("daily-scan"):
        continue
    # Те же имена, что у прежней установки: одновременно работает один бот.
    subprocess.run(["launchctl", "bootout", f"{domain}/{label}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(20):
        loaded = subprocess.run(["launchctl", "print", f"{domain}/{label}"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if loaded.returncode != 0:
            break
        time.sleep(0.5)
    spec = {
        "Label": label,
        "ProgramArguments": [sys.executable, "-u", str(root / "pairs_screener.py"), *args],
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "StandardOutPath": str(logs / f"{label}.out.log"),
        "StandardErrorPath": str(logs / f"{label}.err.log"),
    }
    if label.endswith("telegram-bot"):
        spec["KeepAlive"] = True
    else:
        spec["StartInterval"] = 900
    target = agents / f"{label}.plist"
    with target.open("wb") as f:
        plistlib.dump(spec, f)
    for attempt in range(5):
        result = subprocess.run(["launchctl", "bootstrap", domain, str(target)],
                                capture_output=True, text=True)
        if result.returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError(f"Не удалось загрузить {label}: {result.stderr.strip()}")
    print(f"Запущено: {label}")
