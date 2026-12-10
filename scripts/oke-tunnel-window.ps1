# Runs inside the visible "oke-tunnel (keep open)" window. ASCII-only.
# Reads the 6-digit code key by key: only 0-9 are accepted (by key code, so a Chinese IME cannot turn them into
# other characters), every digit is shown, Backspace deletes, Enter is accepted only at 6 digits.
# The code is handed to ssh through SSH_ASKPASS, so ssh itself never reads the console.
$host.UI.RawUI.WindowTitle = 'oke-tunnel (keep open)'
while ($true) {
  Write-Host 'Verification code (digits only, Esc to quit): ' -ForegroundColor Cyan -NoNewline
  $code = ''
  while ($true) {
    $k = [Console]::ReadKey($true)
    $digit = $null
    if ($k.Key -ge [ConsoleKey]::D0 -and $k.Key -le [ConsoleKey]::D9) { $digit = [int]$k.Key - [int][ConsoleKey]::D0 }
    elseif ($k.Key -ge [ConsoleKey]::NumPad0 -and $k.Key -le [ConsoleKey]::NumPad9) { $digit = [int]$k.Key - [int][ConsoleKey]::NumPad0 }
    if ($null -ne $digit -and $code.Length -lt 6) { $code += "$digit"; Write-Host $digit -NoNewline; continue }
    if ($k.Key -eq 'Backspace' -and $code.Length -gt 0) { $code = $code.Substring(0, $code.Length - 1); Write-Host "`b `b" -NoNewline; continue }
    if ($k.Key -eq 'Escape') { Write-Host ''; exit 1 }
    if ($k.Key -eq 'Enter' -and $code.Length -eq 6) { Write-Host ''; break }
  }
  $env:OKE_TOTP = $code
  $env:SSH_ASKPASS = Join-Path $PSScriptRoot 'oke-tunnel-askpass.cmd'
  $env:SSH_ASKPASS_REQUIRE = 'force'
  $env:DISPLAY = 'dummy:0'
  Write-Host 'Connecting... keep this window open; closing it closes the tunnel.' -ForegroundColor Green
  ssh -N -o NumberOfPasswordPrompts=1 oke-tunnel
  $env:OKE_TOTP = ''
  Write-Host 'Tunnel closed or code rejected. Enter a new code to reconnect.' -ForegroundColor Yellow
}
