"""El hook que bloquea el `sleep` largo, en Bash y en PowerShell."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from conftest import PLUGIN

HOOK = PLUGIN / "hooks/no-esperar.py"


def decide(herramienta: str, comando: str) -> str | None:
    """`deny` si el hook bloquea el comando; None si lo deja pasar."""
    r = subprocess.run([sys.executable, str(HOOK)], capture_output=True, timeout=30,
                       input=json.dumps({"tool_name": herramienta, "tool_input": {"command": comando}}),
                       encoding="utf-8")
    assert r.returncode == 0, r.stderr
    if not r.stdout.strip():
        return None
    return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"]


@pytest.mark.parametrize("comando", [
    "Start-Sleep 590",
    "Start-Sleep -Seconds 300; Get-ChildItem",
    "sleep -s 60",
    "Start-Sleep -Milliseconds 600000",
    "[System.Threading.Thread]::Sleep(120000)",
])
def test_bloquea_el_reloj_de_powershell(comando: str) -> None:
    assert decide("PowerShell", comando) == "deny"


@pytest.mark.parametrize("comando", [
    "Start-Sleep 2",
    "Start-Sleep -Milliseconds 500",
    "[Threading.Thread]::Sleep(3000)",
    "Get-ChildItem -Recurse",
])
def test_deja_pasar_la_plomeria_de_powershell(comando: str) -> None:
    assert decide("PowerShell", comando) is None


def test_sigue_bloqueando_en_bash() -> None:
    assert decide("Bash", "sleep 590; ls") == "deny"
    assert decide("Bash", "python -c 'import asyncio; asyncio.sleep(600)'") == "deny"
    assert decide("Bash", "sleep 1") is None


def test_el_matcher_cubre_powershell() -> None:
    hooks = json.loads((PLUGIN / "hooks/hooks.json").read_text(encoding="utf-8"))
    matchers = {h["matcher"] for h in hooks["hooks"]["PreToolUse"]}
    assert any("PowerShell" in m.split("|") for m in matchers)
    assert any("Bash" in m.split("|") for m in matchers)
