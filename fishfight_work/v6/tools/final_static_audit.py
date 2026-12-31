#!/usr/bin/env python3
"""Static delivery audit only; never claims Windows/Roblox runtime proof."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

FW = Path(__file__).resolve().parents[2]
V6 = FW / "v6"
BUILD = V6 / "build"
FORBIDDEN = {
    "OpenProcess", "ReadProcessMemory", "WriteProcessMemory",
    "CreateRemoteThread", "CreateRemoteThreadEx", "SetWindowsHookEx",
    "SetWindowsHookExA", "SetWindowsHookExW", "InjectDll",
    "K32GetProcessMemoryInfo", "GetProcessMemoryInfo",
}
SOURCE_FORBIDDEN = {
    "OpenProcess(", "ReadProcessMemory(", "WriteProcessMemory(",
    "CreateRemoteThread(", "CreateRemoteThreadEx(", "SetWindowsHookEx",
    "InjectDll", "K32GetProcessMemoryInfo", "GetProcessMemoryInfo",
    "keybd_event", "mouse_event",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pe_info(path: Path):
    p = subprocess.run(["objdump", "-p", str(path)], text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode:
        raise RuntimeError(p.stderr)
    names = re.findall(r"^\s+[0-9a-f]+\s+\d+\s+(\S+)\s*$", p.stdout, re.M)
    return {
        "bytes": path.stat().st_size,
        "sha256": sha(path),
        "imported_dlls": re.findall(r"DLL Name:\s*(\S+)", p.stdout),
        "sendinput_imports": names.count("SendInput"),
        "forbidden_imports": sorted(FORBIDDEN.intersection(names)),
    }


def main():
    source = (V6 / "src" / "fishfight_v6.c").read_text()
    dry = source.find("if(DRY){")
    actual_input = source.find("if(safe){inputOk=act_down()")
    source_checks = {
        "f10_toggle": "#define VK_TOGGLE 0x79" in source,
        "f12_quit": "#define VK_QUIT   0x7B" in source,
        "gdi_capture": "BitBlt" in source,
        "sendinput": "SendInput(1" in source,
        "dry_argument": 'strcmp(argv[1],"dry")==0' in source,
        "dry_branch_precedes_input": 0 <= dry < actual_input,
        "no_forbidden_source_api": not any(x in source for x in SOURCE_FORBIDDEN),
    }
    exes = []
    for name in ("FishFight_Bot_v6.exe", "FishFight_Bot_v6_MAX.exe"):
        root_file = FW / name
        build_file = BUILD / name
        item = {"name": name, "root_exists": root_file.is_file(),
                "build_exists": build_file.is_file()}
        if root_file.is_file():
            item.update(pe_info(root_file))
            item["matches_build"] = build_file.is_file() and sha(root_file) == sha(build_file)
        exes.append(item)
    report = {
        "scope": "static PE/source checks only; no Windows/Roblox runtime proof",
        "exes": exes,
        "source": source_checks,
        "all_static_checks_pass": all(
            x.get("root_exists") and x.get("build_exists") and x.get("matches_build")
            and not x.get("forbidden_imports") and x.get("sendinput_imports", 0) > 0
            for x in exes
        ) and all(source_checks.values()),
    }
    out = FW / "logs_v6" / "final_static_audit.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["all_static_checks_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
