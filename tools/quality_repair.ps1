param(
    [string]$ProjectRoot = "D:\GitHub\QeYsAr-Dev-Telegram-Project-Manager"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)
$Downloads = Join-Path $env:USERPROFILE "Downloads"
$Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Report = Join-Path $Downloads "QButtons-Quality-Repair-$Timestamp.txt"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

New-Item -ItemType Directory -Path $Downloads -Force | Out-Null

function Add-ReportLine([string]$Value = "") {
    Add-Content -LiteralPath $Report -Value $Value -Encoding UTF8
}

function Invoke-PythonCheck {
    param(
        [string]$Title,
        [string[]]$Arguments
    )
    Add-ReportLine ""
    Add-ReportLine ("=" * 78)
    Add-ReportLine $Title
    Add-ReportLine ("Command: python " + ($Arguments -join " "))
    Add-ReportLine ("-" * 78)
    $Output = @(& $Python @Arguments 2>&1)
    $Code = $LASTEXITCODE
    foreach ($Line in $Output) { Add-ReportLine ([string]$Line) }
    Add-ReportLine ""
    Add-ReportLine "Exit code: $Code"
    return $Code
}

if (!(Test-Path -LiteralPath $ProjectRoot -PathType Container)) {
    throw "Project directory not found: $ProjectRoot"
}
if (!(Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Project virtual environment not found: $Python"
}

Set-Location $ProjectRoot
"Q BUTTONS - QUALITY REPAIR REPORT`r`nGenerated: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')`r`nProject: $ProjectRoot`r`nPython: $Python`r`n" | Set-Content -LiteralPath $Report -Encoding UTF8
Add-ReportLine "This script backs up source/test files, applies Ruff safe fixes and formatting, then runs checks. It does not start the Telegram bot and does not touch .env or data/."

# Back up every Python source/test file and project quality config before auto-fixes.
$BackupDir = Join-Path $ProjectRoot "backups"
New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
$BackupZip = Join-Path $BackupDir "quality-repair-$Timestamp.zip"
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$Archive = [System.IO.Compression.ZipFile]::Open($BackupZip, [System.IO.Compression.ZipArchiveMode]::Create)
try {
    $BackupFiles = @()
    foreach ($Folder in @("src", "tests")) {
        $FolderPath = Join-Path $ProjectRoot $Folder
        if (Test-Path -LiteralPath $FolderPath) {
            $BackupFiles += Get-ChildItem -LiteralPath $FolderPath -Recurse -File -Filter "*.py" |
                Where-Object { $_.FullName -notmatch '[\\/](__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache)[\\/]' }
        }
    }
    foreach ($Name in @("pyproject.toml", "requirements.txt", "README.md")) {
        $Path = Join-Path $ProjectRoot $Name
        if (Test-Path -LiteralPath $Path -PathType Leaf) { $BackupFiles += Get-Item -LiteralPath $Path }
    }
    foreach ($File in $BackupFiles) {
        $Relative = $File.FullName.Substring($ProjectRoot.Length).TrimStart('\','/') -replace '\\','/'
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $Archive, $File.FullName, $Relative, [System.IO.Compression.CompressionLevel]::Optimal
        ) | Out-Null
    }
}
finally { $Archive.Dispose() }
Add-ReportLine "Backup: $BackupZip"

# Apply only Ruff's safe fixes. No --unsafe-fixes are used.
$FixCode = Invoke-PythonCheck -Title "RUFF SAFE AUTO-FIX" -Arguments @("-m", "ruff", "check", "--fix", "src", "tests")
$FormatCode = Invoke-PythonCheck -Title "RUFF FORMAT (APPLY)" -Arguments @("-m", "ruff", "format", "src", "tests")
$CompileCode = Invoke-PythonCheck -Title "PYTHON COMPILE" -Arguments @("-m", "compileall", "-q", "src", "tests")
$PytestCode = Invoke-PythonCheck -Title "FULL PYTEST" -Arguments @("-m", "pytest", "-q")
$LintCode = Invoke-PythonCheck -Title "RUFF LINT AFTER REPAIR" -Arguments @("-m", "ruff", "check", "src", "tests")
$FormatCheckCode = Invoke-PythonCheck -Title "RUFF FORMAT CHECK AFTER REPAIR" -Arguments @("-m", "ruff", "format", "--check", "src", "tests")
$MypyCode = Invoke-PythonCheck -Title "MYPY" -Arguments @("-m", "mypy", "src")

Add-ReportLine ""
Add-ReportLine ("=" * 78)
Add-ReportLine "SUMMARY"
Add-ReportLine "Ruff safe auto-fix: $FixCode"
Add-ReportLine "Ruff format apply: $FormatCode"
Add-ReportLine "Compile: $CompileCode"
Add-ReportLine "Pytest: $PytestCode"
Add-ReportLine "Ruff lint: $LintCode"
Add-ReportLine "Ruff format check: $FormatCheckCode"
Add-ReportLine "Mypy: $MypyCode"
Add-ReportLine "Backup: $BackupZip"
Add-ReportLine "Bot started: NO"
Add-ReportLine ".env modified: NO"
Add-ReportLine "data/ modified: NO"

Write-Host "`nQuality repair finished." -ForegroundColor Green
Write-Host "Report: $Report" -ForegroundColor Cyan
Write-Host "Backup: $BackupZip" -ForegroundColor Cyan
Start-Process explorer.exe -ArgumentList "/select,`"$Report`""
