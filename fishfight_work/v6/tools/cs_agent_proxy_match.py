"""Test-only adapter for the original video_speed_bench.py protocol.

The recovered C# proxy leaves CsAgent.start_match() empty.  The production
V6Agent wrapper calls v6_agent_start_match() at each match boundary, so this
adapter sends the existing M command.  It does not edit the locked bench, the
original video_speed_bench.py, or either agent implementation.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_ORIGINAL = _REPO / "recovered_bench" / "fishbot" / "tools" / "dev" / "cs_agent_proxy.py"
_spec = importlib.util.spec_from_file_location("_v6_original_cs_agent_proxy", _ORIGINAL)
if _spec is None or _spec.loader is None:
    raise RuntimeError(f"cannot load original proxy: {_ORIGINAL}")
_original = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_original)


class CsAgent(_original.CsAgent):
    def start_match(self):
        self.p.stdin.write("M\n")
        self.p.stdin.flush()
