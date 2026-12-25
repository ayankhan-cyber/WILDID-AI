# One-time streaming setup (Windows PowerShell): MediaMTX media server + ffmpeg. Run: .\setup_streaming.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$ver = "v1.23.0"
$dir = "tools\mediamtx"
New-Item -ItemType Directory -Force $dir | Out-Null
if (-not (Test-Path "$dir\mediamtx.exe")) {
    $zip = "$dir\mm.zip"
    Invoke-WebRequest "https://github.com/bluenviron/mediamtx/releases/download/$ver/mediamtx_${ver}_windows_amd64.zip" -OutFile $zip
    # keep our own mediamtx.yml; extract only the binary
    Expand-Archive $zip -DestinationPath "$dir\_x" -Force
    Move-Item "$dir\_x\mediamtx.exe" "$dir\mediamtx.exe" -Force
    Remove-Item $zip, "$dir\_x" -Recurse -Force
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
}
Write-Host "Done. Test: python scripts\stream_service.py --test"
