param(
    [string]$OutputDirectory = 'dist-mediaflow-local-nosign',
    [string]$EvidenceDirectory = '.release-runs/local-no-sign-rebuild-20261123',
    [string]$ResourceDirectory = '.release-runs/rollback-before-authenticode-20261123-eadc4cc5/ABORTED-2.1.0-NOT-THE-REQUESTED-VERSION'
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
function Resolve-TaskPath([string]$Value) {
    if ([IO.Path]::IsPathFullyQualified($Value)) { return [IO.Path]::GetFullPath($Value) }
    return [IO.Path]::GetFullPath((Join-Path $PSScriptRoot $Value))
}
function Invoke-Checked([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "本地构建命令失败，退出码 $LASTEXITCODE" }
}
$outputRoot = Resolve-TaskPath $OutputDirectory
$evidenceRoot = Resolve-TaskPath $EvidenceDirectory
$resources = Resolve-TaskPath $ResourceDirectory
$workspaceRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if (-not $outputRoot.StartsWith($workspaceRoot + '\', [StringComparison]::OrdinalIgnoreCase) -or
    -not $evidenceRoot.StartsWith($PSScriptRoot + '\.release-runs\', [StringComparison]::OrdinalIgnoreCase)) {
    throw '输出和临时目录必须位于本工作区的 G 盘范围内。'
}
if (Test-Path -LiteralPath $outputRoot) { throw '目标目录已存在；绝不覆盖旧版。' }
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw '需要现有 .venv；本脚本不联网安装。' }
foreach ($name in @('temp', 'roaming', 'local', 'pyinstaller-cache')) {
    New-Item -ItemType Directory -Path (Join-Path $evidenceRoot $name) -Force | Out-Null
}
$env:TEMP = Join-Path $evidenceRoot 'temp'
$env:TMP = $env:TEMP
$env:APPDATA = Join-Path $evidenceRoot 'roaming'
$env:LOCALAPPDATA = Join-Path $evidenceRoot 'local'
$env:PYINSTALLER_CONFIG_DIR = Join-Path $evidenceRoot 'pyinstaller-cache'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONDONTWRITEBYTECODE = '1'
Invoke-Checked $python @('-B', '-c', 'import PySide6, PyInstaller; print(PySide6.__version__, PyInstaller.__version__)')
Invoke-Checked $python @('-B', 'scripts/stamp_build.py')
$buildDist = Join-Path $evidenceRoot 'build-dist'
Invoke-Checked $python @('-B', '-m', 'PyInstaller', '--noconfirm', '--distpath', $buildDist,
    '--workpath', (Join-Path $evidenceRoot 'pyinstaller-work'), 'MediaFlow.spec')
$collected = [IO.Path]::GetFullPath((Join-Path $buildDist 'MediaFlow'))
if (-not $collected.StartsWith($evidenceRoot + '\', [StringComparison]::OrdinalIgnoreCase) -or
    -not (Test-Path -LiteralPath (Join-Path $collected 'MediaFlow.exe'))) { throw '构建目录不正确。' }
# 只移动本次生成的目录，不移动或覆盖任何旧发行版。
Move-Item -LiteralPath $collected -Destination $outputRoot -ErrorAction Stop
$toolTarget = Join-Path $outputRoot 'tools'
New-Item -ItemType Directory -Path $toolTarget | Out-Null
foreach ($name in @('yt-dlp.exe', 'ffmpeg.exe', 'ffprobe.exe', 'MediaFlow.Recycle.exe',
    'FFmpeg-LICENSE', 'FFmpeg-README.txt', 'yt-dlp-LICENSE.txt', 'yt-dlp-THIRD_PARTY_LICENSES.txt', 'provenance.json')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot ('tools/' + $name)) -Destination $toolTarget
}
$browserTarget = Join-Path $toolTarget 'webview2'
New-Item -ItemType Directory -Path $browserTarget | Out-Null
Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'tools/webview2') -File | ForEach-Object {
    if ($_.Extension -in @('.exe', '.dll', '.config', '.txt')) {
        Copy-Item -LiteralPath $_.FullName -Destination $browserTarget
    }
}
$licenseRoot = Join-Path $outputRoot 'licenses'
New-Item -ItemType Directory -Path $licenseRoot | Out-Null
foreach ($license in Get-ChildItem -LiteralPath (Join-Path $resources 'licenses') -Force) {
    if ($license.Name -notmatch '^(cryptography|cffi|pycparser)-') {
        Copy-Item -LiteralPath $license.FullName -Destination $licenseRoot -Recurse
    }
}
foreach ($document in @('LICENSE', 'THIRD_PARTY_NOTICES.md', 'LOCAL_ROLLBACK.md',
    'MEDIAFLOW_LIBRARY.md', 'MEDIAFLOW_TOOLS.md', 'MEDIAFLOW_BATCH_IMPORT.md',
    'MEDIAFLOW_WEBVIEW2.md', 'MEDIAFLOW_RECOVERY.md', 'MEDIAFLOW_TRACKS.md', 'MEDIAFLOW_STORAGE.md', 'DOUYIN_IMAGEPOST.md')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $document) -Destination $outputRoot
}
$identity = Join-Path $evidenceRoot 'runtime-identity.json'
$exe = Join-Path $outputRoot 'MediaFlow.exe'
$process = Start-Process -FilePath $exe -ArgumentList @('--build-info', ('"' + $identity + '"')) -WindowStyle Hidden -PassThru
if (-not $process.WaitForExit(60000)) { $process.Kill($true); throw '实际 EXE 标识检查超过 60 秒。' }
if ($process.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $identity)) { throw '实际 EXE 标识检查失败。' }
Copy-Item -LiteralPath $identity -Destination (Join-Path $outputRoot 'build-info.json')
$signature = Get-AuthenticodeSignature -LiteralPath $exe
if ($signature.Status.ToString() -ne 'NotSigned') { throw '本地重建版必须是未进行应用代码签名的 EXE。' }
Invoke-Checked $python @('-B', 'scripts/check_local_build.py', '--release-dir', $outputRoot,
    '--runtime-identity', $identity, '--report', (Join-Path $evidenceRoot 'local-build-verification.json'))
Write-Output ('LOCAL_UNSIGNED_BUILD=' + $exe)
