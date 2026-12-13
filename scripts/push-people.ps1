# push-people (PowerShell)
#
# Dot-source this file from your PowerShell profile:
#   . "F:\002-workspace\ty-multiverse\peoplesystem-terraform-oke\scripts\push-people.ps1"
# Run scripts\install-push-people.ps1 once to add that line automatically.
#
# Keep this file ASCII-only. Windows PowerShell 5.1 reads BOM-less UTF-8 as ANSI,
# so non-ASCII characters corrupt the string literals and break parsing.

# Bump this whenever the script changes. It is printed on every run so that a
# pasted log immediately shows which version produced it - the profile only
# re-reads this file when it loads, so a stale session is easy to miss.
$script:PushPeopleVersion = '2026.12.13-2'

# Re-reads this file into the current session. Use after the repo copy changes,
# instead of remembering `. $PROFILE` (which also re-runs everything else).
function push-people-reload {
  . "$PSCommandPath"
  Write-Host "reloaded push-people v$script:PushPeopleVersion" -ForegroundColor Green
}

# ---- one-connection upload helpers (2026-12-10) -------------------------------------------
# oke-node sits behind the bastion (ProxyJump) and every ssh/scp call logs into the bastion again, which asks for a
# phone verification code each time. scp + ssh therefore meant two codes. These helpers pack everything into ONE tar
# and stream it through ONE ssh call that also runs the migrate script, so there is a single login and a single code.

# Packs files (full paths) into one tar with bsdtar (System32\tar.exe; Git's GNU tar reads "C:" as a remote host).
# A UTF-8 name list is added as _push_names.txt so the server can prove the (Chinese) file names survived the trip.
function New-PushTar {
  param([string[]]$Files, [string]$OutFile)
  $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
  if (-not (Test-Path $tar)) { throw "tar.exe not found at $tar" }
  if (Test-Path $OutFile) { Remove-Item -Force $OutFile }

  # Everything goes into ONE staging folder (hard links: no extra disk space; a copy if the volume differs) so a single
  # `tar -c` call writes the archive. Appending with `tar -r` makes bsdtar re-read the archive and mangle Chinese names.
  $stage = Join-Path ([System.IO.Path]::GetTempPath()) ('push-people-' + [Guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $stage | Out-Null
  try {
    $names = @()
    foreach ($f in $Files) {
      $name = [System.IO.Path]::GetFileName($f)
      $names += $name
      $dest = Join-Path $stage $name
      try { New-Item -ItemType HardLink -Path $dest -Target $f -ErrorAction Stop | Out-Null }
      catch { Copy-Item -LiteralPath $f -Destination $dest }
    }
    [System.IO.File]::WriteAllText((Join-Path $stage '_push_names.txt'), (($names -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    & $tar -cf $OutFile -C $stage .
    if ($LASTEXITCODE -ne 0) { throw "tar failed (code $LASTEXITCODE)" }
  } finally {
    Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue
  }
  return $OutFile
}

# Runs Exe with ArgLine and feeds TarFile to its stdin byte for byte (PowerShell's own pipe would re-encode it).
# stdout/stderr stay on the console, and ssh asks for the verification code on the console, not on stdin.
# Starts the upload connection. With -Code, ssh takes the phone code through SSH_ASKPASS (same helper as oke-tunnel),
# so it logs in right away and then waits on stdin while the local files are still being prepared.
function Start-PushSsh {
  param([string]$Exe, [string]$ArgLine, [string]$Code)
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $Exe
  $psi.Arguments = $ArgLine
  $psi.UseShellExecute = $false
  $psi.RedirectStandardInput = $true
  if (-not $Code) { return [System.Diagnostics.Process]::Start($psi) }
  $old = @{}
  foreach ($n in 'OKE_TOTP', 'SSH_ASKPASS', 'SSH_ASKPASS_REQUIRE', 'DISPLAY') { $old[$n] = [Environment]::GetEnvironmentVariable($n) }
  try {
    $env:OKE_TOTP = $Code
    $env:SSH_ASKPASS = Join-Path $PSScriptRoot 'oke-tunnel-askpass.cmd'
    $env:SSH_ASKPASS_REQUIRE = 'force'
    $env:DISPLAY = 'dummy:0'
    return [System.Diagnostics.Process]::Start($psi)
  } finally {
    foreach ($n in $old.Keys) { [Environment]::SetEnvironmentVariable($n, $old[$n]) }
  }
}

# Digits only, read by key code so a Chinese IME cannot change them. Returns $null on Esc.
function Read-PushCode {
  Write-Host 'Verification code (6 digits, Esc to quit): ' -ForegroundColor Cyan -NoNewline
  $code = ''
  while ($true) {
    $k = [Console]::ReadKey($true)
    $digit = $null
    if ($k.Key -ge [ConsoleKey]::D0 -and $k.Key -le [ConsoleKey]::D9) { $digit = [int]$k.Key - [int][ConsoleKey]::D0 }
    elseif ($k.Key -ge [ConsoleKey]::NumPad0 -and $k.Key -le [ConsoleKey]::NumPad9) { $digit = [int]$k.Key - [int][ConsoleKey]::NumPad0 }
    if ($null -ne $digit -and $code.Length -lt 6) { $code += "$digit"; Write-Host $digit -NoNewline; continue }
    if ($k.Key -eq 'Backspace' -and $code.Length -gt 0) { $code = $code.Substring(0, $code.Length - 1); Write-Host "`b `b" -NoNewline; continue }
    if ($k.Key -eq 'Escape') { Write-Host ''; return $null }
    if ($k.Key -eq 'Enter' -and $code.Length -eq 6) { Write-Host ''; return $code }
  }
}

function Send-PushTar {
  param([string]$Exe, [string]$ArgLine, [string]$TarFile, $Process)
  $proc = if ($Process) { $Process } else { Start-PushSsh -Exe $Exe -ArgLine $ArgLine }
  $fs = [System.IO.File]::OpenRead($TarFile)
  try {
    $in = $proc.StandardInput.BaseStream
    $buf = New-Object byte[] 1048576
    $total = [Math]::Max($fs.Length, 1); $sent = 0; $nextMark = 10
    while (($n = $fs.Read($buf, 0, $buf.Length)) -gt 0) {
      try { $in.Write($buf, 0, $n); $in.Flush() } catch { break }   # ssh already exited (login failed): stop feeding it
      $sent += $n
      $pct = [int](100 * $sent / $total)
      if ($pct -ge $nextMark -and $pct -lt 100) {   # a line every 10 percent; the first one only appears after login succeeded
        Write-Host ("  uploaded {0} / {1} MB ({2}%)" -f [Math]::Round($sent / 1MB, 1), [Math]::Round($total / 1MB, 1), $pct) -ForegroundColor DarkGray
        $nextMark = $pct - ($pct % 10) + 10
      }
    }
    Write-Host "  upload sent, waiting for the server to finish (migrating into the pod) ..." -ForegroundColor DarkGray
  } finally {
    $fs.Close()
    try { $proc.StandardInput.Close() } catch { }
  }
  $proc.WaitForExit()
  return $proc.ExitCode
}

# Server side, runs before the migrate script: the tar was unpacked into Base/_push; check every name from
# _push_names.txt exists byte for byte (a wrong locale could garble Chinese names) and nothing else came along,
# then move the files into Base where the migrate script expects them. Any mismatch aborts with nothing moved.
function Get-PushRemotePrefix {
  param([string]$Base = '/tmp')
  $tpl = @'
set -u
BASE=@@BASE@@
cd "$BASE/_push" || { echo "ERROR: upload folder missing"; exit 1; }
fail() { echo "[x] $1 - nothing was migrated. Run: push-people -Legacy"; cd "$BASE"; rm -rf "$BASE/_push"; exit 1; }
[ -f _push_names.txt ] || fail "name list missing"
bad=0
while IFS= read -r nm; do
  [ -z "$nm" ] && continue
  [ -f "./$nm" ] || { echo "ERROR: file name did not survive the transfer: $nm"; bad=1; }
done < _push_names.txt
want=$(grep -c . _push_names.txt)
got=$(find . -maxdepth 1 -type f ! -name _push_names.txt | wc -l | tr -d ' ')
[ "$bad" = 0 ] || fail "file names changed in transit"
[ "$got" = "$want" ] || fail "expected $want files but received $got"
rm -f _push_names.txt
find . -maxdepth 1 -type f -exec mv -f -t "$BASE" {} +
cd "$BASE" && rmdir "$BASE/_push"
echo "received $got files over one connection"
'@
  return $tpl.Replace('@@BASE@@', $Base)
}

# 320 px WebP thumbnails, made here because oke-node has no ffmpeg. Reused while newer than the png.
function New-PushThumbnails {
  param([string[]]$Pngs, [string]$OutDir)
  if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "[!] ffmpeg not found: uploading without thumbnails (winget install Gyan.FFmpeg)" -ForegroundColor Yellow
    return
  }
  if (-not (Test-Path $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }
  foreach ($png in $Pngs) {
    $out = Join-Path $OutDir ([System.IO.Path]::GetFileNameWithoutExtension($png) + '.webp')
    if (-not ((Test-Path -LiteralPath $out) -and ((Get-Item -LiteralPath $out).LastWriteTime -gt (Get-Item -LiteralPath $png).LastWriteTime))) {
      & ffmpeg -nostdin -loglevel error -y -i $png -vf "scale='min(320,iw)':-2" -frames:v 1 -c:v libwebp -quality 80 $out
      if ($LASTEXITCODE -ne 0) { Write-Host "[!] thumbnail failed: $png" -ForegroundColor Yellow; continue }
    }
    $out
  }
}

function push-people {
  param([switch]$Legacy)   # -Legacy = old scp + ssh path (two verification codes)
  Write-Host "push-people v$script:PushPeopleVersion" -ForegroundColor DarkGray

  $src  = "$HOME\Pictures\images\characters"
  $work = Join-Path $src ".faststart"

  if (-not (Test-Path $src)) {
    Write-Host "[x] Directory not found: $src" -ForegroundColor Red
    return
  }

  # first level png/mp4 only (non-recursive); ignores subfolders like characters_padded\ and .faststart\
  $files = @(Get-ChildItem -Path $src -File | Where-Object { $_.Extension -eq '.png' -or $_.Extension -eq '.mp4' })
  if ($files.Count -eq 0) {
    Write-Host "[x] No png/mp4 files in $src" -ForegroundColor Red
    return
  }

  $pngs = @($files | Where-Object { $_.Extension -eq '.png' })
  $mp4s = @($files | Where-Object { $_.Extension -eq '.mp4' })
  $uploads = @($pngs | ForEach-Object { $_.FullName })

  # migrate into the image-server pod (overwrite same names, keep the rest) and
  # build pair-videos.json manifest from the pod's real directory listing

  # single-quoted here-string: PowerShell must NOT expand $(...) or $f - the remote shell handles them.
  #
  # Sent to ssh base64-encoded (see below), never as a raw argument or piped
  # via stdin. PowerShell 5.1 mangles double quotes when handing raw text as
  # an argument to a native exe, which silently turned printf '{"files":[' into
  # printf '{files:[' and produced invalid JSON - base64 has no quotes to mangle.
  $remote = @'
set -u
POD=$(kubectl get pod -l app=image-server -o jsonpath="{.items[0].metadata.name}")
if [ -z "$POD" ]; then echo "ERROR: image-server pod not found"; exit 1; fi

# kubectl cp can fail on a single file (seen 2026-11-17: 231 uploaded, 230 migrated, then /tmp was wiped and the
# file was lost). Retry, check the size in the pod, and keep any file that still fails so it can be retried.
n=0
thumb_failed=0
: > /tmp/_failed.txt
total=0
for f in /tmp/*.png /tmp/*.mp4; do [ -f "$f" ] && total=$((total+1)); done
echo "migrating $total files into the pod (progress every 10 files) ..."
i=0; t0=$(date +%s)
for f in /tmp/*.png /tmp/*.mp4; do
  [ -f "$f" ] || continue
  i=$((i+1))
  if [ $((i % 10)) -eq 0 ] || [ "$i" -eq "$total" ]; then echo "  [$i/$total] $(( $(date +%s) - t0 ))s  $(basename "$f")"; fi
  name=$(basename "$f"); want=$(wc -c < "$f" | tr -d ' '); ok=0
  for try in 1 2 3; do
    if kubectl cp "$f" "$POD:/images/people/$name" >/dev/null 2>&1; then
      got=$(kubectl exec "$POD" -- wc -c "/images/people/$name" 2>/dev/null | awk '{print $1}')
      if [ "$got" = "$want" ]; then ok=1; break; fi
    fi
    sleep 2
  done
  if [ "$ok" = 1 ]; then n=$((n+1)); else echo "$name" >> /tmp/_failed.txt; fi
  # BEGIN thumbnail publish
  # The webp was made on the uploading PC (oke-node has no ffmpeg) and arrived next to the png.
  if [ "$ok" = 1 ] && [[ "$name" == *.png ]]; then
    thumb=${f%.png}.webp
    if [ -s "$thumb" ] && kubectl exec -i "$POD" -- sh -c '
          dir=/images/people/thumbs
          mkdir -p "$dir" || exit 1
          tmp=$(mktemp "$dir/.upload.XXXXXX") || exit 1
          trap '\''rm -f -- "$tmp"'\'' EXIT
          cat > "$tmp" && [ -s "$tmp" ] && chmod 644 "$tmp" && mv -f -- "$tmp" "$dir/$1"
        ' sh "${name%.png}.webp" < "$thumb"; then
      echo "thumbnail written: ${name%.png}.webp"
      rm -f -- "$thumb"
    else
      echo "WARN: thumbnail not published for $name (missing webp or PVC permissions)" >&2
      thumb_failed=1
    fi
  fi
  # END thumbnail publish
done
echo "migrated $n files into $POD"
if [ -s /tmp/_failed.txt ]; then
  echo "[x] FAILED to migrate (kept in oke-node:/tmp, run push-people again):"; sed 's/^/    /' /tmp/_failed.txt
fi

# manifest: the frontend "build video cache" reads this in ONE request instead of
# brute-forcing thousands of HEAD probes. It is also the only way 3+ person
# videos (A_B_C.mp4) can ever be discovered - probing those is O(N^3).
# Remove leftover double-underscore typos that are now redundant.
# Only deletes A__B.mp4 when the collapsed A_B.mp4 also exists, so the content
# is provably still present - never deletes anything unique.
kubectl exec "$POD" -- sh -c 'cd /images/people 2>/dev/null || exit 0
for f in *__*.mp4; do
  [ -e "$f" ] || continue
  g=$(printf "%s" "$f" | sed "s/__*/_/g")
  if [ "$g" != "$f" ] && [ -e "$g" ]; then
    rm -f "$f" && echo "removed redundant $f (kept $g)"
  fi
done'

# Only combo videos matter: the frontend needs A_B.mp4 / A_B_C.mp4. Solo clips
# (Wavo.mp4, Draeny2.mp4 ...) have no underscore and are ignored anyway, so
# filtering them here keeps the manifest small and skips oddly-encoded names.
kubectl exec "$POD" -- ls -1 /images/people 2>/dev/null \
  | grep '\.mp4$' | grep '_' > /tmp/_mp4s.txt
v=$(wc -l < /tmp/_mp4s.txt | tr -d ' ')

# This block deliberately contains NO double-quote character anywhere.
# PowerShell 5.1 strips double quotes when handing arguments to a native exe,
# which silently turned printf {"files":[ into printf {files:[ and produced
# invalid JSON that nobody noticed. The quote is generated at runtime via \042,
# so no transport can break it again.
Q=$(printf '\042')
{
  printf '{'
  printf '%sfiles%s:[' "$Q" "$Q"
  first=1
  while IFS= read -r line; do
    if [ "$first" -eq 1 ]; then first=0; else printf ','; fi
    printf '%s%s%s' "$Q" "$line" "$Q"
  done < /tmp/_mp4s.txt
  printf ']}'
  printf '\n'
} > /tmp/pair-videos.json

expected_head=$(printf '{%sfiles%s:[' "$Q" "$Q")
actual_head=$(head -c 10 /tmp/pair-videos.json)
if [ "$actual_head" != "$expected_head" ]; then
  echo "ERROR: manifest is malformed - not uploading"
  echo "  expected: $expected_head"
  echo "  actual  : $actual_head"
  for f in /tmp/*.png /tmp/*.mp4; do [ -f "$f" ] && ! grep -qx "$(basename "$f")" /tmp/_failed.txt && rm -f "$f"; done; rm -f /tmp/_mp4s.txt /tmp/pair-videos.json
  exit 1
fi

if kubectl cp /tmp/pair-videos.json "$POD:/images/people/pair-videos.json" >/dev/null 2>&1; then
  echo "manifest written: $v combo videos"
  echo "  3+ person entries: $(grep -c '_.*_' /tmp/_mp4s.txt || true)"
else
  echo "WARN: manifest upload failed"
fi

for f in /tmp/*.png /tmp/*.mp4; do [ -f "$f" ] && ! grep -qx "$(basename "$f")" /tmp/_failed.txt && rm -f "$f"; done; rm -f /tmp/_mp4s.txt /tmp/pair-videos.json
if [ -s /tmp/_failed.txt ]; then echo "cleaned /tmp (except the failed files above)"; else rm -f /tmp/_failed.txt; echo "cleaned /tmp"; fi
exit "$thumb_failed"
'@

  # The script travels base64-encoded as an argument (stdin carries the tar; quotes and CR/LF cannot be mangled).
  if (-not $Legacy) { $remote = (Get-PushRemotePrefix) + "`n" + $remote }
  $remoteB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes(($remote -replace "`r`n", "`n")))

  # Log in FIRST, so the code is asked while you are still at the keyboard; everything after this is unattended.
  $session = $null
  if (-not $Legacy) {
    $totp = Read-PushCode
    if (-not $totp) { return }
    $sshExe = (Get-Command ssh -ErrorAction Stop).Source
    $hello = "echo '>>> LOGGED IN - you can walk away now <<<'"
    $session = Start-PushSsh -Exe $sshExe -Code $totp -ArgLine "-o NumberOfPasswordPrompts=1 -o ServerAliveInterval=30 oke-node `"$hello; rm -rf /tmp/_push; mkdir -p /tmp/_push && tar -xf - -C /tmp/_push && echo $remoteB64 | base64 -d | bash`""
    Write-Host "  logging in ... wait for the LOGGED IN line before leaving" -ForegroundColor DarkGray
    Start-Sleep -Seconds 8
    if ($session.HasExited) { Write-Host "[x] login failed (wrong or used code?). Nothing was uploaded." -ForegroundColor Red; return }
  }

  try {

  # 0) Remux every mp4 with faststart (moov atom moved to the head).
  #    Without it the browser must download the whole clip before the first
  #    frame can play, which makes hover-to-play stall for seconds.
  #    -c copy means no re-encode: lossless and nearly as fast as a file copy.
  if ($mp4s.Count -gt 0) {
    if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
      Write-Host "[x] ffmpeg not found in PATH. Install it first:" -ForegroundColor Red
      Write-Host "    winget install Gyan.FFmpeg" -ForegroundColor DarkGray
      return
    }
    if (-not (Test-Path $work)) { New-Item -ItemType Directory -Path $work | Out-Null }

    Write-Host "[0/3] faststart remux: $($mp4s.Count) mp4 (-c copy, no re-encode) ..." -ForegroundColor Cyan
    $converted = 0
    $reused = 0
    $renamed = 0
    $skippedDup = 0
    $failedRemux = @()
    $taken = @{}

    # Process already-correct names first so that when both A_B.mp4 and A__B.mp4
    # exist, the properly-named one wins and the typo copy is dropped.
    $ordered = @($mp4s | Where-Object { $_.Name -notmatch '__' }) +
               @($mp4s | Where-Object { $_.Name -match '__' })

    foreach ($m in $ordered) {
      # Collapse accidental repeated underscores: A__B__C.mp4 -> A_B_C.mp4.
      # The frontend splits on '_', so a doubled underscore yields empty members
      # and the file is rejected. Fix it here instead of in every consumer.
      $targetName = [regex]::Replace($m.Name, '_{2,}', '_')

      if ($taken.ContainsKey($targetName)) {
        Write-Host "    [-] duplicate after normalize, skipping: $($m.Name)" -ForegroundColor Yellow
        $skippedDup++
        continue
      }
      $taken[$targetName] = $true

      if ($targetName -ne $m.Name) {
        Write-Host "    [~] $($m.Name) -> $targetName" -ForegroundColor Yellow
        $renamed++
      }

      $out = Join-Path $work $targetName
      # already processed and newer than the source -> reuse
      if ((Test-Path $out) -and ((Get-Item $out).LastWriteTime -gt $m.LastWriteTime)) {
        $uploads += $out
        $reused++
        continue
      }
      & ffmpeg -y -v error -i $m.FullName -c copy -movflags +faststart $out
      if ($LASTEXITCODE -eq 0) {
        $uploads += $out
        $converted++
      } else {
        Write-Host "    [!] remux failed: $($m.Name) - uploading original (still not faststart)" -ForegroundColor Yellow
        $failedRemux += $m.Name
        $uploads += $m.FullName
      }
    }
    Write-Host "      converted $converted, reused $reused, renamed $renamed, skipped-dup $skippedDup" -ForegroundColor DarkGray

    # Verify the outputs really are faststart: moov must appear before mdat.
    # Trusting ffmpeg's exit code is not enough - some files came out fine
    # according to the exit code yet still had moov at the tail, and the
    # fallback-to-original path only printed one line that was easy to miss.
    $notFastStart = @()
    foreach ($u in $uploads) {
      if (-not $u.EndsWith('.mp4')) { continue }
      try {
        $fs = [System.IO.File]::OpenRead($u)
        $buf = New-Object byte[] 2048
        $read = $fs.Read($buf, 0, 2048)
        $fs.Close()
        $text = [System.Text.Encoding]::ASCII.GetString($buf, 0, $read)
        $iMoov = $text.IndexOf('moov')
        $iMdat = $text.IndexOf('mdat')
        if ($iMdat -ge 0 -and ($iMoov -lt 0 -or $iMdat -lt $iMoov)) {
          $notFastStart += [System.IO.Path]::GetFileName($u)
        }
      } catch { }
    }

    if ($notFastStart.Count -gt 0 -or $failedRemux.Count -gt 0) {
      Write-Host ""
      Write-Host "  ================ WARNING ================" -ForegroundColor Yellow
      if ($notFastStart.Count -gt 0) {
        Write-Host "  $($notFastStart.Count) file(s) still NOT faststart (hover will stall):" -ForegroundColor Yellow
        foreach ($f in $notFastStart) { Write-Host "    - $f" -ForegroundColor Yellow }
        Write-Host "  Try a real re-encode: ffmpeg -i in.mp4 -movflags +faststart out.mp4" -ForegroundColor DarkGray
      }
      if ($failedRemux.Count -gt 0) {
        Write-Host "  $($failedRemux.Count) file(s) ffmpeg could not read (likely corrupt):" -ForegroundColor Yellow
        foreach ($f in $failedRemux) { Write-Host "    - $f" -ForegroundColor Yellow }
        Write-Host "  Inspect with: ffprobe <file>" -ForegroundColor DarkGray
      }
      Write-Host "  =========================================" -ForegroundColor Yellow
      Write-Host ""
    } else {
      Write-Host "      verified: moov is at the head for every mp4" -ForegroundColor DarkGray
    }
  }

  if ($pngs.Count -gt 0) {
    Write-Host "      making thumbnails for $($pngs.Count) png ..." -ForegroundColor Cyan
    $uploads += @(New-PushThumbnails -Pngs @($pngs | ForEach-Object { $_.FullName }) -OutDir (Join-Path $work 'thumbs'))
  }

  if ($Legacy) {
    # 1) single scp call = single SSH handshake (per-file scp would re-handshake every time)
    Write-Host "[1/3] Uploading $($uploads.Count) files to oke-node:/tmp/ (legacy: expect two verification codes) ..." -ForegroundColor Cyan
    & scp $uploads "oke-node:/tmp/"
    if ($LASTEXITCODE -ne 0) {
      Write-Host "[x] scp failed (code $LASTEXITCODE)" -ForegroundColor Red
      return
    }
    Write-Host "[2/3] Migrating into image-server pod ..." -ForegroundColor Cyan
    Write-Host "[3/3] Writing pair-videos.json manifest and cleaning /tmp ..." -ForegroundColor Cyan
  } else {
    # one tar, one ssh call: upload + migrate + manifest + cleanup behind a single login (a single verification code)
    $tarFile = Join-Path ([System.IO.Path]::GetTempPath()) 'push-people.tar'
    Write-Host "[1/2] Packing $($uploads.Count) files ..." -ForegroundColor Cyan
    New-PushTar -Files $uploads -OutFile $tarFile | Out-Null
    $mb = [Math]::Round((Get-Item $tarFile).Length / 1MB, 1)
    Write-Host "[2/2] Uploading $mb MB and migrating over the connection opened at the start ..." -ForegroundColor Cyan
  }


  if ($Legacy) {
    & ssh oke-node "echo $remoteB64 | base64 -d | bash"
    $code = $LASTEXITCODE
  } else {
    if ($session.HasExited) { Write-Host "[x] the connection closed while files were being prepared - run push-people again" -ForegroundColor Red; return }
    $code = Send-PushTar -Process $session -TarFile $tarFile
    Remove-Item -Force $tarFile -ErrorAction SilentlyContinue
  }
  if ($code -ne 0) {
    Write-Host "[!] remote step exited with code $code" -ForegroundColor Yellow
    if (-not $Legacy) { Write-Host "    If the single-connection upload keeps failing, run: push-people -Legacy (two codes)" -ForegroundColor Yellow }
    return
  }

  # [verify] Fetch the manifest from the SAME public URL the frontend uses.
  # A successful upload is not proof: previously the file landed but its content
  # was not valid JSON, so the frontend silently fell back to probing and the
  # 3-person videos never showed up. Verify the end state, not the step.
  $url = "https://tymultiverse.cc/images/people/pair-videos.json"
  Write-Host ""
  Write-Host "[verify] $url" -ForegroundColor Cyan
  try {
    $stamp = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    $resp = Invoke-WebRequest -Uri "$url`?t=$stamp" -UseBasicParsing -TimeoutSec 20
    $json = $resp.Content | ConvertFrom-Json
    $total = @($json.files).Count
    $tri = @($json.files | Where-Object { ($_ -split '_').Count -ge 3 }).Count
    Write-Host "  [ok] manifest valid: $total videos, $tri with 3+ people" -ForegroundColor Green
    if ($tri -eq 0) {
      Write-Host "  [!] no 3+ person videos found - check filenames look like A_B_C.mp4" -ForegroundColor Yellow
    }
  } catch {
    Write-Host "  [x] manifest check FAILED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "      The frontend will fall back to probing and 3-person videos" -ForegroundColor Red
    Write-Host "      will NOT appear. Do not skip this." -ForegroundColor Red
  }

  Write-Host ""
  Write-Host "[ok] Done. Hard-refresh (Ctrl+Shift+R), then click 'build video cache'" -ForegroundColor Green
  Write-Host "     once on the palais group page." -ForegroundColor Green
  } finally {
    # Ctrl+C or an early return must not leave a logged-in ssh behind.
    if ($session -and -not $session.HasExited) { $session.Kill() }
  }
}
