$ErrorActionPreference = 'Stop'

$installDir = Join-Path $env:LOCALAPPDATA 'Programs\kind'
New-Item -ItemType Directory -Path $installDir -Force | Out-Null
$kindPath = Join-Path $installDir 'kind.exe'
$temporaryPath = Join-Path $installDir 'kind.download'

curl.exe -fsSL --retry 4 --retry-all-errors --connect-timeout 15 --max-time 300 'https://kind.sigs.k8s.io/dl/v0.30.0/kind-windows-amd64' -o $temporaryPath
if ($LASTEXITCODE -ne 0) {
    Remove-Item $temporaryPath -ErrorAction SilentlyContinue
    throw 'kind download failed'
}

Move-Item -Path $temporaryPath -Destination $kindPath -Force
& $kindPath version
