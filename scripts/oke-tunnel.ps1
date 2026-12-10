# oke-tunnel: ONE bastion login (one phone verification code) that keeps 127.0.0.1:2222 -> oke-node:22 open.
# Afterwards `ssh oke-node-tunnel "<command>"` needs only the key - no code - until this window is closed.
# Hosts oke-tunnel / oke-node-tunnel live in ~/.ssh/config (docs/OKE_TUNNEL.md). Keep this file ASCII-only.
#
#   powershell -ExecutionPolicy Bypass -File scripts\oke-tunnel.ps1          # open (or reuse) the tunnel
#   powershell -ExecutionPolicy Bypass -File scripts\oke-tunnel.ps1 -Check   # exit 0 if usable, 1 if not

param([switch]$Check)

function Test-OkeTunnel {
  & ssh -o BatchMode=yes -o ConnectTimeout=6 oke-node-tunnel true 2>$null
  return ($LASTEXITCODE -eq 0)
}

if (Test-OkeTunnel) {
  Write-Host "oke-tunnel is up: ssh oke-node-tunnel works without a code." -ForegroundColor Green
  exit 0
}
if ($Check) {
  Write-Host "oke-tunnel is down." -ForegroundColor Yellow
  exit 1
}

# A visible window, because the bastion asks for the code on the console. Closing it closes the tunnel.
$shell = if (Get-Command pwsh -ErrorAction SilentlyContinue) { 'pwsh' } else { 'powershell' }
$inner = "`$host.UI.RawUI.WindowTitle = 'oke-tunnel (keep open)'; " +
         "Write-Host 'Enter the verification code ONCE. Keep this window open; closing it closes the tunnel.' -ForegroundColor Cyan; " +
         "ssh -N oke-tunnel; Write-Host 'Tunnel closed.' -ForegroundColor Yellow"
Start-Process $shell -ArgumentList '-NoExit', '-Command', $inner
Write-Host "Opened the oke-tunnel window. Type the verification code there once." -ForegroundColor Cyan

# Wait up to 3 minutes for the user to type the code.
for ($i = 0; $i -lt 36; $i++) {
  Start-Sleep -Seconds 5
  if (Test-OkeTunnel) { Write-Host "oke-tunnel is up." -ForegroundColor Green; exit 0 }
}
Write-Host "oke-tunnel did not come up within 3 minutes." -ForegroundColor Yellow
exit 1
