# SSH 存取強化（2026-12-09 起）

## 拓樸

```mermaid
flowchart LR
  W[Windows 工作機] -->|ssh oke-bastion| B[bastion-xxtsrx<br/>140.245.61.250]
  M[Mac] -->|ssh oke-bastion| B
  B -->|ProxyJump, NSG 只放行 22 到 operator| O[operator-xxtsrx<br/>10.0.0.69<br/>ssh config 名稱 oke-node]
  O -->|kubectl| K[OKE 節點]
```

`~/.ssh/config` 裡的 `oke-node` 其實是 **operator 管理主機**（10.0.0.69），不是 K8s 工作節點。

## 1. 跳板機 22 port 來源（限 IP 已撤回）

- 位置：VCN `oke-xxtsrx` → NSG `bastion-xxtsrx` → 入站規則 TCP 22。
- 2026-12-09 來源曾從 `0.0.0.0/0` 改成家用 IP `/32`。同日撤回，又改回 `0.0.0.0/0`（描述 `Allow SSH ingress to bastion (key + TOTP required, 2026-12-09)`），原因是 Mac 和外出時都要能連。目前的防護是金鑰加手機驗證碼（見第 2 節）。
- 子網的 Default Security List 沒有 22 port 規則，所以只有這條 NSG 規則控制 SSH。
- 改完後約有幾十秒延遲才生效。
- 這條規則是在主控台手動改的，terraform 沒有管。

**若要再限 IP：** 把來源改成 `/32`。之後如果連線逾時，先用 `curl -4 https://api.ipify.org` 查目前 IP，再跟規則比對。

## 2. 跳板機雙因素：金鑰＋手機驗證碼（2026-12-09 啟用）

- 原本計畫用 Windows Hello 綁定金鑰（`ecdsa-sk`），但這台是 Windows 10，內建的 OpenSSH 只接受外接的 USB 金鑰，不能用 Windows Hello，所以改成手機驗證碼（TOTP）。
- 跳板機（Oracle Linux 8.10）安裝 EPEL 的 `google-authenticator`，PAM 只要求驗證碼，不要求 Linux 密碼。sshd 設定 `AuthenticationMethods publickey,keyboard-interactive`。
- 只在跳板機設定；operator 只能經由跳板機進去，等於也一起受到保護。
- 啟用時排了 `systemd-run` 計時器，時間到會自動還原。另外保留一條已登入的連線，並在新連線測試成功後才取消計時器。第一次因為測試時計時器已經跑完、設定被還原，又重做了一次。
- 備份檔：跳板機上的 `/etc/ssh/sshd_config.before-totp-20261209`、`/etc/pam.d/sshd.before-totp-20261209`。
- 操作手冊（含緊急備用碼保管箱、手機不見怎麼辦、怎麼還原）：skill `bastion-ssh-totp`。
- **影響**：AI 工具不能再自己直接 `ssh oke-node`，每次連線都要使用者輸入驗證碼。

## 3. 尚未處理

- `PermitRootLogin` 還是 `yes`，可以改成 `no`。
- 兩台電腦共用的 `id_ed25519` 還是沒有密碼保護。現在要連進來還得有驗證碼，所以金鑰外流的風險降低了。
