# Prepares this folder on a new computer: Python 3.12, .venv and the required packages.
# Started by install.bat. Everything stays inside the program folder; no administrator needed.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # The progress bar makes downloads many times slower.
$env:PYTHONUTF8 = '1'  # Otherwise pip cannot log a Thai folder name.
$env:PYTHONPATH = $null
$env:PYTHONHOME = $null

$root = $PSScriptRoot
$venvPython = Join-Path $root '.venv\Scripts\python.exe'
$ownFolder = Join-Path $root '.python'
$ownPython = Join-Path $ownFolder 'tools\python.exe'

# The Python Software Foundation's own package on nuget.org. Change all three lines together.
$packageUrl = 'https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg'
$packageSha256 = '0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8'
$packageSize = '14 MB'

function Test-Python([string]$exe, [string[]]$options = @()) {
    # True only for a 64-bit Python 3.12 that really starts.
    $code = 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32 else 1)'
    try {
        $ErrorActionPreference = 'SilentlyContinue'
        & $exe @options -c $code 2>&1 | Out-Null
        return $LASTEXITCODE -eq 0
    }
    catch { return $false }
}

function Install-WithPythonManager {
    # Python Manager can unpack a Python here without changing the others on the computer.
    if (-not (Get-Command 'pymanager.exe' -ErrorAction SilentlyContinue)) { return $false }
    Write-Host '      ไม่พบ Python 3.12 ในเครื่อง กำลังดาวน์โหลดด้วย Python Manager...'
    $partial = Join-Path $root '.python-partial'
    try {
        foreach ($folder in $partial, $ownFolder) {
            if (Test-Path -LiteralPath $folder) { Remove-Item -LiteralPath $folder -Recurse -Force }
        }
        & pymanager.exe install --yes "--target=$(Join-Path $partial 'tools')" 3.12-64 | Out-Host
        if ($LASTEXITCODE -ne 0) { return $false }
        Move-Item -LiteralPath $partial -Destination $ownFolder
        return Test-Python $ownPython
    }
    catch { return $false }
    finally {
        if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Recurse -Force }
    }
}

function Get-OwnPython {
    Write-Host "      กำลังดาวน์โหลด Python 3.12 จาก nuget.org ($packageSize)..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $package = Join-Path $root '.python-download.zip'
    $partial = Join-Path $root '.python-partial'
    try {
        for ($attempt = 1; ; $attempt++) {
            try {
                Invoke-WebRequest -Uri $packageUrl -OutFile $package -UseBasicParsing -TimeoutSec 300
                break
            }
            catch {
                if ($attempt -ge 3) { throw "ดาวน์โหลด Python ไม่สำเร็จ: $($_.Exception.Message)" }
                Start-Sleep -Seconds 3
            }
        }
        if ((Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash -ne $packageSha256) {
            throw 'ไฟล์ Python ที่ดาวน์โหลดมาไม่ครบหรือถูกแก้ไข จึงไม่ใช้ไฟล์นี้'
        }
        foreach ($folder in $partial, $ownFolder) {
            if (Test-Path -LiteralPath $folder) { Remove-Item -LiteralPath $folder -Recurse -Force }
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($package, $partial)
        Move-Item -LiteralPath $partial -Destination $ownFolder
    }
    finally {
        foreach ($leftover in $package, $partial) {
            if (Test-Path -LiteralPath $leftover) { Remove-Item -LiteralPath $leftover -Recurse -Force }
        }
    }
    if (-not (Test-Python $ownPython)) { throw 'Python ที่ดาวน์โหลดมาเปิดไม่ได้บนเครื่องนี้' }
}

try {
    Write-Host ''
    Write-Host '=========================================='
    Write-Host ' ติดตั้ง MTPDFLogo'
    Write-Host '=========================================='
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'โปรแกรมนี้ใช้ได้กับ Windows 64-bit เท่านั้น' }

    Write-Host '[1/3] ตรวจ Python 3.12...'
    if (-not (Test-Python $venvPython)) {
        $base = $ownPython
        $options = @()
        # With .exe, because a stray file named just 'py' in PATH would be picked first.
        if (Test-Python 'py.exe' @('-3.12')) { $base = 'py.exe'; $options = @('-3.12') }
        elseif (-not (Test-Python $ownPython) -and -not (Install-WithPythonManager)) { Get-OwnPython }
        & $base @options -m venv --clear (Join-Path $root '.venv')
        if ($LASTEXITCODE -ne 0) { throw 'สร้างโฟลเดอร์ .venv ไม่สำเร็จ' }
    }

    Write-Host '[2/3] ดาวน์โหลดและติดตั้งส่วนประกอบ (ครั้งแรกอาจใช้เวลาหลายนาที)...'
    & $venvPython -m pip install --disable-pip-version-check -c (Join-Path $root 'constraints.txt') $root
    if ($LASTEXITCODE -ne 0) { throw 'ติดตั้งส่วนประกอบไม่สำเร็จ ตรวจอินเทอร์เน็ตและพื้นที่ว่างในไดรฟ์' }

    Write-Host '[3/3] ตรวจว่าโปรแกรมเปิดได้...'
    & $venvPython -c 'import mtpdflogo.presentation.main_window'
    if ($LASTEXITCODE -ne 0) { throw 'ติดตั้งแล้วแต่โปรแกรมเปิดไม่ได้ ดูข้อความด้านบน' }

    Write-Host ''
    Write-Host 'ติดตั้งเสร็จแล้ว ดับเบิลคลิก start.bat เพื่อเปิดโปรแกรม' -ForegroundColor Green
    exit 0
}
catch {
    Write-Host ''
    Write-Host "[ผิดพลาด] $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'แก้ตามข้อความด้านบน แล้วกด install.bat อีกครั้ง ทำซ้ำได้ ไม่มีอะไรเสียหาย'
    exit 1
}
