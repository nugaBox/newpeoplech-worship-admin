# OBS 정리·업데이트 (관리자 권한 필요 — 실행하면 Windows가 관리자 확인 창을 띄운다)
#   1) 쓰지 않는 StreamFX 플러그인 폴더를 지운다(OBS 33에서 로드 실패 → "플러그인 오류" 창의 원인).
#      지우기 전 사본: 06 방송\OBS\_백업\20261212-obs-설정\StreamFX-plugin
#   2) OBS 공식 설치 파일(GitHub obsproject/obs-studio 최신 릴리스, x64 Installer)을 받아 조용히 설치한다.
# OBS가 켜져 있으면 멈춘다(방송 중 업데이트 방지).
#   powershell -ExecutionPolicy Bypass -File bin\obs-update.ps1          (둘 다)
#   powershell -ExecutionPolicy Bypass -File bin\obs-update.ps1 -NoUpdate (StreamFX만 정리)
param([switch]$NoUpdate)

$ErrorActionPreference = 'Stop'
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    if ($NoUpdate) { $argList += '-NoUpdate' }
    Start-Process powershell -Verb RunAs -ArgumentList $argList
    exit 0
}

if (Get-Process obs64 -ErrorAction SilentlyContinue) {
    Write-Host 'OBS가 켜져 있습니다. OBS를 끈 뒤 다시 실행하세요.'
    Read-Host '엔터를 누르면 닫힙니다'
    exit 1
}

$streamfx = 'C:\ProgramData\obs-studio\plugins\StreamFX'
if (Test-Path $streamfx) {
    Remove-Item $streamfx -Recurse -Force
    Write-Host "StreamFX 플러그인 폴더를 지웠습니다: $streamfx"
} else {
    Write-Host 'StreamFX 플러그인 폴더가 이미 없습니다.'
}

if (-not $NoUpdate) {
    $exe = 'C:\Program Files\obs-studio\bin\64bit\obs64.exe'
    $installed = if (Test-Path $exe) { (Get-Item $exe).VersionInfo.ProductVersion } else { '' }
    $rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/obsproject/obs-studio/releases/latest' -TimeoutSec 30
    $asset = $rel.assets | Where-Object { $_.name -like 'OBS-Studio-*-Windows-x64-Installer.exe' } | Select-Object -First 1
    Write-Host "설치된 버전 $installed / 최신 $($rel.tag_name)"
    if ($installed -eq $rel.tag_name) {
        Write-Host '이미 최신입니다.'
    } elseif (-not $asset) {
        Write-Host '최신 릴리스에서 Windows 설치 파일을 찾지 못했습니다. OBS 도움말 > 업데이트 확인으로 하세요.'
    } else {
        $dst = Join-Path $env:TEMP $asset.name
        Write-Host "받는 중: $($asset.browser_download_url) ($([math]::Round($asset.size / 1MB)) MB)"
        Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $dst -UseBasicParsing
        $sig = Get-AuthenticodeSignature $dst
        if ($sig.Status -ne 'Valid') { throw "설치 파일 서명이 올바르지 않습니다($($sig.Status)). 설치하지 않습니다: $dst" }
        Write-Host "서명 확인: $($sig.SignerCertificate.Subject)"
        Start-Process -FilePath $dst -ArgumentList '/S' -Wait
        Remove-Item $dst -Force
        Write-Host "설치 후 버전: $((Get-Item $exe).VersionInfo.ProductVersion)"
    }
}
Read-Host '끝났습니다. 엔터를 누르면 닫힙니다'
