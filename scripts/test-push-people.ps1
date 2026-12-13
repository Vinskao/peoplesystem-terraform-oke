# Self-test for the one-connection upload helpers in push-people.ps1 (no network, no verification code needed).
#   powershell -NoProfile -File scripts\test-push-people.ps1
# The "server" is Git Bash's GNU tar under LC_ALL=C (the worst case for Chinese file names).
# Keep this file ASCII-only (Windows PowerShell 5.1); Chinese names are built from code points.

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'push-people.ps1')

$bash = 'C:\Program Files\Git\bin\bash.exe'
if (-not (Test-Path $bash)) { Write-Host 'SKIP: Git Bash not found'; exit 0 }

$script:failed = 0
function Check([bool]$ok, [string]$what) {
  if ($ok) { Write-Host "  ok   $what" -ForegroundColor Green } else { Write-Host "  FAIL $what" -ForegroundColor Red; $script:failed++ }
}
function ToBash([string]$p) { return '/' + $p.Substring(0, 1).ToLower() + ($p.Substring(2) -replace '\\', '/') }
function Sha([string]$path) {   # Get-FileHash is missing on some 5.1 installs
  $h = [System.Security.Cryptography.SHA256]::Create()
  $fs = [System.IO.File]::OpenRead($path)
  try { return [BitConverter]::ToString($h.ComputeHash($fs)) } finally { $fs.Close() }
}

$root = Join-Path ([System.IO.Path]::GetTempPath()) ('pp-test-' + [Guid]::NewGuid().ToString('N'))
$srcA = Join-Path $root 'chars'; $srcB = Join-Path $root 'chars\.faststart'
New-Item -ItemType Directory -Path $srcA, $srcB | Out-Null
$rng = New-Object System.Random 42
$cjk = ([string][char]0x6797) + [char]0x6587 + [char]0x9E97   # three Chinese characters

# 130 png (forces tar chunking) + Chinese names + binary payloads that contain CR/LF and 0xFF bytes
$files = @()
for ($i = 0; $i -lt 130; $i++) {
  $b = New-Object byte[] (2000 + $i); $rng.NextBytes($b)
  $b[0] = 13; $b[1] = 10; $b[2] = 255
  $f = Join-Path $srcA ("c$i.png"); [System.IO.File]::WriteAllBytes($f, $b); $files += $f
}
foreach ($n in @("$cjk.png", "Wavo_$cjk.mp4")) {
  $b = New-Object byte[] 50000; $rng.NextBytes($b)
  $d = if ($n.EndsWith('.mp4')) { $srcB } else { $srcA }   # mp4 comes from the second folder, like faststart outputs
  $f = Join-Path $d $n; [System.IO.File]::WriteAllBytes($f, $b); $files += $f
}

Write-Host 'New-PushThumbnails (local ffmpeg; oke-node has none)'
$png = Join-Path $srcA "thumb $cjk.png"
& ffmpeg -nostdin -loglevel error -y -f lavfi -i "color=red:size=640x960" -frames:v 1 $png
$made = @(New-PushThumbnails -Pngs @($png) -OutDir (Join-Path $root 'thumbs'))
Check ($made.Count -eq 1 -and [System.IO.Path]::GetFileName($made[0]) -eq "thumb $cjk.webp") 'one webp named after the png'
Check ((& ffprobe -v error -show_entries stream=width,height -of csv=p=0 $made[0]) -eq '320,480') 'thumbnail is 320 px wide'
Remove-Item -LiteralPath $png

Write-Host 'New-PushTar + Send-PushTar (through a fake ssh = bash + GNU tar, LC_ALL=C)'
$tarFile = Join-Path $root 'up.tar'
New-PushTar -Files $files -OutFile $tarFile | Out-Null
Check (Test-Path $tarFile) 'tar was created'

$out = Join-Path $root 'server\_push'; New-Item -ItemType Directory -Path $out | Out-Null
$arg = '-c "LC_ALL=C tar -xf - -C ' + (ToBash $out) + '"'
$code = Send-PushTar -Exe $bash -ArgLine $arg -TarFile $tarFile
Check ($code -eq 0) 'streamed tar was accepted (exit 0)'
Check (Test-Path (Join-Path $out '_push_names.txt')) 'name list travelled with the files'
Check ((@(Get-ChildItem $out -File).Count) -eq ($files.Count + 1)) 'every file arrived (plus the name list)'
$sent = @{}; foreach ($f in $files) { $sent[[System.IO.Path]::GetFileName($f)] = (Sha $f) }
$bad = 0
foreach ($k in $sent.Keys) {
  $p = Join-Path $out $k
  if (-not (Test-Path -LiteralPath $p) -or (Sha $p) -ne $sent[$k]) { $bad++ }
}
Check ($bad -eq 0) 'all bytes identical, Chinese names intact'

Write-Host 'login first, upload later (ssh is started before the files are ready)'
$late = Join-Path $root 'server\late'; New-Item -ItemType Directory -Path $late | Out-Null
$early = Start-PushSsh -Exe $bash -ArgLine ('-c "LC_ALL=C tar -xf - -C ' + (ToBash $late) + '"') -Code '123456'
Check (-not $env:OKE_TOTP) 'the code does not stay in this session'
Start-Sleep -Seconds 3
Check (-not $early.HasExited) 'connection waits while local work runs'
$code = Send-PushTar -Process $early -TarFile $tarFile
Check ($code -eq 0 -and (@(Get-ChildItem $late -File).Count) -eq ($files.Count + 1)) 'files arrive over the connection opened earlier'

Write-Host 'Get-PushRemotePrefix (server-side name check)'
$base = Join-Path $root 'server'
$prefix = Get-PushRemotePrefix -Base (ToBash $base)
$prefixFile = Join-Path $root 'prefix.sh'
[System.IO.File]::WriteAllText($prefixFile, ($prefix -replace "`r`n", "`n"), (New-Object System.Text.UTF8Encoding($false)))
& $bash (ToBash $prefixFile) | Out-Host
Check ($LASTEXITCODE -eq 0) 'prefix accepted a clean upload'
Check ((Test-Path (Join-Path $base "$cjk.png")) -and -not (Test-Path (Join-Path $base '_push'))) 'files moved into the base folder, _push removed'

# garbled name: the list says one thing, the file system has another -> abort and clean up, move nothing
$base2 = Join-Path $root 'server2'; New-Item -ItemType Directory -Path (Join-Path $base2 '_push') | Out-Null
[System.IO.File]::WriteAllBytes((Join-Path $base2 '_push\wrong-name.png'), [byte[]](1, 2, 3))
[System.IO.File]::WriteAllText((Join-Path $base2 '_push\_push_names.txt'), "$cjk.png`n", (New-Object System.Text.UTF8Encoding($false)))
$prefix2File = Join-Path $root 'prefix2.sh'
[System.IO.File]::WriteAllText($prefix2File, ((Get-PushRemotePrefix -Base (ToBash $base2)) -replace "`r`n", "`n"), (New-Object System.Text.UTF8Encoding($false)))
& $bash (ToBash $prefix2File) 2>&1 | Out-Host
Check ($LASTEXITCODE -ne 0) 'prefix aborts when a file name did not survive'
Check ((@(Get-ChildItem $base2 -Force).Count) -eq 0) 'nothing was moved and the upload folder was removed'

Write-Host 'script hygiene'
$raw = [System.IO.File]::ReadAllBytes((Join-Path $PSScriptRoot 'push-people.ps1'))
Check (@($raw | Where-Object { $_ -gt 127 }).Count -eq 0) 'push-people.ps1 is ASCII-only (PowerShell 5.1 safe)'

Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
if ($script:failed -gt 0) { Write-Host "$script:failed check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'all checks passed' -ForegroundColor Green
