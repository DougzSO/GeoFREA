# Claude Code hook wrapper for doc_sync.py.
# Usage (from .claude/settings.local.json): doc_sync_hook.ps1 SessionStart | Stop
# The hook input JSON arrives on stdin. A missing interpreter is reported as a failed sync, never as a clean one.
param([Parameter(Mandatory = $true)][ValidateSet('SessionStart', 'Stop')][string]$Event)

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$venv = Join-Path $root '.venv\Scripts\python.exe'
$python = if (Test-Path $venv) { $venv } else { (Get-Command python -ErrorAction SilentlyContinue).Source }
$script = Join-Path $PSScriptRoot 'doc_sync.py'
$stdin = [Console]::In.ReadToEnd()

# Local, untracked event log (`.claude/doc-sync-events.jsonl`): event, UTC timestamp, outcome and the exit code of the
# checker only; never the hook input, paths or any content. A failure to write it is swallowed and changes nothing.
function Write-HookEvent([string]$Outcome, [int]$Code) {
    try {
        $line = '{{"event":"{0}","ts":"{1}","outcome":"{2}","exit_code":{3}}}' -f $Event, [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ'), $Outcome, $Code
        [System.IO.File]::AppendAllText((Join-Path $root '.claude\doc-sync-events.jsonl'), $line + "`n", (New-Object System.Text.UTF8Encoding($false)))
    }
    catch { }
}

if (-not $python) {
    if ($Event -eq 'Stop') {
        $active = $false
        try { $active = [bool](($stdin | ConvertFrom-Json).stop_hook_active) } catch { }
        if ($active) { '{"systemMessage":"doc_sync: Python not found; the sync is NOT confirmed."}' }
        else { '{"decision":"block","reason":"doc_sync: Python interpreter not found, so the documentation sync is not confirmed."}' }
    }
    else { '{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"doc_sync: Python not found; documentation state unknown."}}' }
    Write-HookEvent 'error' -1
    exit 0
}

$syncScript = Join-Path $PSScriptRoot 'status_sync.py'
$syncOutput = & $python -I $syncScript --root $root 2>&1
$syncCode = $LASTEXITCODE
if ($syncCode -ne 0) {
    if ($Event -eq 'Stop') {
        $active = $false
        try { $active = [bool](($stdin | ConvertFrom-Json).stop_hook_active) } catch { }
        if ($active) { '{"systemMessage":"status_sync failed; projection is not confirmed."}' }
        else { '{"decision":"block","reason":"status_sync failed; projection is not confirmed."}' }
    }
    else {
        '{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"status_sync failed; projection is not confirmed."}}'
    }
    Write-HookEvent 'error' $syncCode
    exit 0
}
if ($Event -eq 'SessionStart') { $out = & $python -I $script --root $root session-start --hook }
else { $out = $stdin | & $python -I $script --root $root stop-check }
$code = $LASTEXITCODE
$out
$text = ($out | Out-String)
$outcome = if ($code -ne 0) { 'error' } elseif ($text -match '"decision"\s*:\s*"block"') { 'block' } else { 'allow' }
Write-HookEvent $outcome $code
exit 0
