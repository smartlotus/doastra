# =============================================================================
# Doastra isolation launcher (T00) - the ONLY supported Python entry point.
#
# Contract: ISOLATION_AND_LAYOUT.md / IMPLEMENTATION_PLAN.md section 6.
#   1. cwd must be NEW_ROOT (doastra).
#   2. .runtime cache/temp subdirectories are created before anything runs.
#   3. Process-level env vars redirect every writable cache to doastra and
#      disable bytecode writing; the old (read-only) Python is invoked with -B.
#   4. Module whitelist: 'pytest' and 'spatial.*' only.
#   5. No string is ever concatenated into a shell command line: the child is
#      launched as an argument array (splatting).
#
# Usage:
#   & .\scripts\launch.ps1 -Module pytest -ModuleArgs @('tests/spatial','-q')
#   & .\scripts\launch.ps1 -Module spatial.inventory -ModuleArgs @('--output-root','C:\...\runs\bootstrap')
#
# Exit codes: 0 full pass, 2 contract/isolation error, 3 budget/pause,
# 4 runtime fault (propagated from the child process).
# =============================================================================

param(
    [Parameter(Mandatory = $true, Position = 0)][string]$Module,
    [Parameter(Mandatory = $false, Position = 1, ValueFromRemainingArguments = $true)][string[]]$ModuleArgs = @()
)

$ErrorActionPreference = 'Stop'

$NewRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ResourcesPath = Join-Path $NewRoot 'configs\resources.json'
$RuntimeDir = Join-Path $NewRoot '.runtime'

function Exit-Contract([string]$Msg) {
    Write-Output ("[launch:contract-error] " + $Msg)
    exit 2
}

# --- resource contract -------------------------------------------------------
if (-not (Test-Path -LiteralPath $ResourcesPath)) {
    Exit-Contract ("resources.json missing: " + $ResourcesPath)
}
try {
    $resources = Get-Content -LiteralPath $ResourcesPath -Raw -Encoding UTF8 | ConvertFrom-Json
} catch {
    Exit-Contract ("resources.json is not valid JSON: " + $_.Exception.Message)
}
$Python = $resources.python_interpreter
if ([string]::IsNullOrWhiteSpace($Python)) {
    Exit-Contract "resources.json has no python_interpreter"
}
if (-not (Test-Path -LiteralPath $Python)) {
    Exit-Contract ("python_interpreter does not exist (no auto-substitution allowed): " + $Python)
}

# --- module whitelist --------------------------------------------------------
$allowed = ($Module -eq 'pytest') -or ($Module -like 'spatial.*')
if (-not $allowed) {
    Exit-Contract ("module '" + $Module + "' is not whitelisted (allowed: pytest, spatial.*)")
}

# --- cwd must be NEW_ROOT ----------------------------------------------------
Set-Location -LiteralPath $NewRoot

# --- create .runtime subdirectories BEFORE any Python process starts ---------
$runtimeSubdirs = @(
    'cache', 'cache\hf', 'cache\hf\hub', 'cache\hf\datasets', 'cache\torch',
    'cache\numba', 'tmp', 'pytest', 'matplotlib', 'torch_extensions', 'cuda',
    'logs'
)
foreach ($d in $runtimeSubdirs) {
    $p = Join-Path $RuntimeDir $d
    if (-not (Test-Path -LiteralPath $p)) {
        New-Item -ItemType Directory -Path $p -Force | Out-Null
    }
}

# --- process-level environment (saved and restored around the child) ---------
$SrcDir = Join-Path $NewRoot 'src'
$envMap = [ordered]@{
    'PYTHONDONTWRITEBYTECODE' = '1'
    'PYTHONNOUSERSITE'        = '1'
    'PYTHONPATH'              = $SrcDir
    'PYTHONUTF8'              = '1'
    'HF_HOME'                 = (Join-Path $RuntimeDir 'cache\hf')
    'HF_HUB_CACHE'            = (Join-Path $RuntimeDir 'cache\hf\hub')
    'HF_DATASETS_CACHE'       = (Join-Path $RuntimeDir 'cache\hf\datasets')
    'HF_HUB_OFFLINE'          = '1'
    'HF_DATASETS_OFFLINE'     = '1'
    'TORCH_HOME'              = (Join-Path $RuntimeDir 'cache\torch')
    'TORCH_EXTENSIONS_DIR'    = (Join-Path $RuntimeDir 'torch_extensions')
    'MPLCONFIGDIR'            = (Join-Path $RuntimeDir 'matplotlib')
    'XDG_CACHE_HOME'          = (Join-Path $RuntimeDir 'cache')
    'TMP'                     = (Join-Path $RuntimeDir 'tmp')
    'TEMP'                    = (Join-Path $RuntimeDir 'tmp')
    'TMPDIR'                  = (Join-Path $RuntimeDir 'tmp')
    'CUDA_CACHE_PATH'         = (Join-Path $RuntimeDir 'cuda')
    'NUMBA_CACHE_DIR'         = (Join-Path $RuntimeDir 'cache\numba')
}

$saved = @{}
foreach ($k in $envMap.Keys) {
    $saved[$k] = [Environment]::GetEnvironmentVariable($k, 'Process')
}
foreach ($k in $envMap.Keys) {
    [Environment]::SetEnvironmentVariable($k, $envMap[$k], 'Process')
}

$childCode = 4
try {
    # Argument-array invocation only; nothing is pasted into a shell string.
    & $Python -B -m $Module @ModuleArgs
    if ($null -ne $LASTEXITCODE) { $childCode = $LASTEXITCODE }
} catch {
    Write-Output ("[launch:runtime-error] failed to start child python: " + $_.Exception.Message)
    $childCode = 4
} finally {
    foreach ($k in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($k, $saved[$k], 'Process')
    }
}

exit $childCode
