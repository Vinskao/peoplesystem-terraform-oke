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

## 1. 跳板機 22 port 只開放家用 IP（已完成）

- 位置：VCN `oke-xxtsrx` → NSG `bastion-xxtsrx` → 入站規則 TCP 22。
- 2026-12-09 來源從 `0.0.0.0/0` 改成家用 IP `/32`（描述 `Allow SSH ingress to bastion from owner home IP only`）。
- 子網的 Default Security List 沒有 22 port 規則，所以只有這條 NSG 規則控制 SSH。
- 改完後約有幾十秒延遲才生效。
- 這條規則是在主控台手動改的，terraform 沒有管。

**家用 IP 變了連不上時：** 用 `curl -4 https://api.ipify.org` 查新 IP，到上面那條 NSG 規則改來源。在外面要連，同樣把當下的 IP 加成另一條 `/32`，用完刪掉。

## 2. 改用硬體綁定金鑰（進行中）

目標是每台電腦各用自己無法匯出的金鑰，取代兩台電腦共用、沒有密碼保護的 `id_ed25519`：

- **Windows**：用 Windows 內建 OpenSSH（9.5）產生 `ecdsa-sk` 金鑰，每次連線用 Windows Hello 確認。Git Bash 的 ssh 不能呼叫 Windows Hello。
- **Mac**：用 Secretive 在 Secure Enclave 產生金鑰，每次連線按 Touch ID。

新公鑰要加到三個地方：

1. 跳板機的 `authorized_keys`
2. operator 主機的 `authorized_keys`
3. 節點池的 SSH 公鑰（只影響之後新建的節點）

兩台電腦都測試成功後，才移除舊的 `id_ed25519`。
