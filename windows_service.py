"""Control the logon trigger of the task created by the Windows local launcher."""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading


_LOCK = threading.Lock()
_TASK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskPath '\' -TaskName 'DolaPoolLocal'
$actions = @($task.Actions)
$triggers = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' })
if ($actions.Count -ne 1 -or $triggers.Count -ne 1 -or
    $actions[0].Execute -ne $env:DOLA_EXPECTED_PYTHON -or
    $actions[0].Arguments.Trim('"') -ne $env:DOLA_EXPECTED_LAUNCHER -or
    $actions[0].WorkingDirectory -ne $env:DOLA_EXPECTED_DIRECTORY) {
    throw 'DolaPoolLocal does not match this installation.'
}
if ($env:DOLA_SET_LOGIN_STARTUP -in @('0', '1')) {
    $enabled = $env:DOLA_SET_LOGIN_STARTUP -eq '1'
    if ($triggers[0].Enabled -ne $enabled) {
        $triggers[0].Enabled = $enabled
        $null = Set-ScheduledTask -TaskPath '\' -TaskName 'DolaPoolLocal' -Trigger $task.Triggers
    }
    if ($enabled -and $task.State -eq 'Disabled') {
        $null = Enable-ScheduledTask -TaskPath '\' -TaskName 'DolaPoolLocal'
    }
    $task = Get-ScheduledTask -TaskPath '\' -TaskName 'DolaPoolLocal'
    $triggers = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' })
}
ConvertTo-Json -Compress ([bool]($task.State -ne 'Disabled' -and $triggers[0].Enabled))
"""


def login_autostart(launcher: str, enabled: bool | None = None) -> bool:
    env = {
        **os.environ,
        "DOLA_EXPECTED_PYTHON": sys.executable,
        "DOLA_EXPECTED_LAUNCHER": launcher,
        "DOLA_EXPECTED_DIRECTORY": str(Path(__file__).resolve().parent),
        "DOLA_SET_LOGIN_STARTUP": "" if enabled is None else str(int(enabled)),
    }
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    with _LOCK:
        result = subprocess.run(
            [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _TASK_SCRIPT],
            env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Windows Task Scheduler failed")
    active = json.loads(result.stdout)
    if not isinstance(active, bool) or (enabled is not None and active != enabled):
        raise RuntimeError("Windows Task Scheduler did not confirm the requested state")
    return active
