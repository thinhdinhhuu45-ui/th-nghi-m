#!/usr/bin/env python3
"""Static delivery checks; these do not claim Windows/Roblox runtime proof."""
from __future__ import annotations
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

V6 = Path(__file__).resolve().parents[1]
BUILD = V6 / "build"
EXES = [BUILD / "FishFight_Bot_v6_MAX.exe", BUILD / "FishFight_Bot_v6.exe"]
FORBIDDEN = {
    "OpenProcess", "ReadProcessMemory", "WriteProcessMemory",
    "CreateRemoteThread", "SetWindowsHookEx", "SetWindowsHookExA",
    "SetWindowsHookExW", "InjectDll", "CreateRemoteThreadEx",
}

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def imports(path: Path):
    p = subprocess.run(["objdump", "-p", str(path)], text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode:
        raise RuntimeError(p.stderr)
    names = re.findall(r"^\s+[0-9a-f]+\s+\d+\s+(\S+)\s*$", p.stdout, re.M)
    # The expression above also catches some non-import rows; intersect with
    # the known forbidden names and retain all DLL names for the report.
    dlls = re.findall(r"DLL Name:\s*(\S+)", p.stdout)
    return dlls, sorted(FORBIDDEN.intersection(names))

def main():
    report = {"scope": "static PE/source checks only", "exes": []}
    for exe in EXES:
        if not exe.is_file():
            report["exes"].append({"path": str(exe), "exists": False})
            continue
        dlls, bad = imports(exe)
        report["exes"].append({
            "path": str(exe), "exists": True, "bytes": exe.stat().st_size,
            "sha256": sha(exe), "imported_dlls": dlls,
            "forbidden_imports": bad,
        })
    source = (V6 / "src" / "fishfight_v6.c").read_text()
    report["source"] = {
        "f10_toggle": "#define VK_TOGGLE 0x79" in source,
        "f12_quit": "#define VK_QUIT   0x7B" in source,
        "sendinput": "SendInput(1" in source,
        "gdi_capture": "BitBlt" in source,
        "no_process_memory_api_in_runtime": not any(x in source for x in
            ("ReadProcessMemory(", "WriteProcessMemory(", "OpenProcess(")),
    }
    report["all_static_checks_pass"] = all(
        x.get("exists") and not x.get("forbidden_imports") for x in report["exes"]
    ) and all(report["source"].values())
    out = V6.parent / "logs_v6" / "delivery_static_checks.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["all_static_checks_pass"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
