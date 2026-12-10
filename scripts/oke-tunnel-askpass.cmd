@echo off
rem Called by ssh (SSH_ASKPASS) for the bastion verification prompt; prints the code read by oke-tunnel-window.ps1.
echo %OKE_TOTP%
