$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

Write-Host "1/3 生成应用图标..."
python tools/make_icon.py

Write-Host "2/3 清理旧产物并打包..."
$exe = Join-Path $PSScriptRoot "ScoreBalancer.exe"
$buildDir = Join-Path $PSScriptRoot "build"
$icon = Join-Path $PSScriptRoot "assets\app.ico"
$versionFile = Join-Path $PSScriptRoot "packaging\version_info.txt"
if (Test-Path -LiteralPath $exe) {
    Remove-Item -LiteralPath $exe -Force
}
if (Test-Path -LiteralPath $buildDir) {
    Remove-Item -LiteralPath $buildDir -Recurse -Force
}
python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "ScoreBalancer" `
    --icon $icon `
    --add-data "$icon;assets" `
    --version-file $versionFile `
    --distpath $PSScriptRoot `
    --workpath $buildDir `
    --specpath $buildDir `
    "run_scorecal.py"

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller 打包失败。"
}

if (-not (Test-Path $exe)) {
    throw "没有找到打包后的 exe：$exe"
}
if (Test-Path -LiteralPath $buildDir) {
    Remove-Item -LiteralPath $buildDir -Recurse -Force
}

Write-Host "3/3 打包完成：$exe"
Get-Item $exe | Select-Object Name, Length, LastWriteTime | Format-List
