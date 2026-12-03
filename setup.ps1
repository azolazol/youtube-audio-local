$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Find-Python {
    foreach ($candidate in @('py', 'python', "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe")) {
        if (Get-Command $candidate -ErrorAction SilentlyContinue) {
            $prefix = @()
            if ($candidate -eq 'py') { $prefix = @('-3') }
            try {
                & $candidate @prefix -c 'import sys; assert sys.version_info >= (3,11)' 2>$null
                if ($LASTEXITCODE -eq 0) { return @{Command=$candidate; Prefix=$prefix} }
            } catch {}
        }
    }
    return $null
}
$python = Find-Python
if (-not $python) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw 'Python 3.11+ is required. Install Python from https://www.python.org/downloads/windows/ then run install.cmd again.'
    }
    Write-Host 'Installing Python 3.12 for this Windows user through winget...'
    winget install --id Python.Python.3.12 --exact --scope user --source winget
    if ($LASTEXITCODE -ne 0) { throw 'Python installation did not complete.' }
    $env:Path = [Environment]::GetEnvironmentVariable('Path','User') + ';' + [Environment]::GetEnvironmentVariable('Path','Machine')
    $python = Find-Python
    if (-not $python) { throw 'Close this window and run install.cmd again to load Python.' }
}
$pythonCommand = $python.Command
$pythonPrefix = $python.Prefix
& $pythonCommand @pythonPrefix tools.py
if ($LASTEXITCODE -ne 0) { throw 'Dependency setup failed. See the message above.' }
Write-Host 'Installation complete. Double-click start.cmd to open the web app.' -ForegroundColor Green
