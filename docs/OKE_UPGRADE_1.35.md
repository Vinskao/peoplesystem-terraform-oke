# OKE 升級：v1.30.1 → v1.35

期限：2026-12-21 00:00 UTC（之後 1.34 以下不受支援）。控制面**不能降版**，每次按升級前先確認。
現況盤點日：2026-12-07。

## 現況

- Basic cluster `oke`（ap-singapore-2），控制面與兩個節點都是 v1.30.1。
- 節點 2 × A1（各 1 vCPU、約 8 GB、aarch64、Oracle Linux 8.10、cgroup v1），node pool `np1`。
- SSH 的 `oke-node`（10.0.0.69）是管理主機，不是工作節點，換節點後 SSH 設定不用改。
- 叢集由 terraform-oci-oke 建立。用主控台升級後，不要拿舊的 `kubernetes_version` 跑 `terraform apply`。

## 順序

```mermaid
flowchart TD
  P["準備：備份、解除節點綁定"] --> A["控制面 1.31 → 1.32 → 1.33"]
  A --> B["逐台換節點到 1.33"]
  B --> C["升級 ingress-nginx 1.15、cert-manager 1.20"]
  C --> D["控制面 1.34 → 1.35"]
  D --> E["逐台換節點到 1.35"]
  E --> V["驗收"]
```

節點可以落後控制面最多三個 minor，所以只需換兩輪，不用每版都換。

## 準備

1. 資料庫備份：手動各跑一次 `db-backup`、`keycloak-db-backup` 並確認成功。
2. 角色圖片：`F:\backup\oke-images-people-20261207.tar`；期間有新上傳就重備。縮圖可重產。
3. 郵件資料：`ty-mail` 用 hostPath `/var/lib/ty-mail`（10.0.158.183），含 ARC 簽章私鑰；換節點前要另存，否則重建的金鑰與 DNS 記錄不一致。
4. 解除節點 IP 綁定。新節點的 IP 不同，下列項目會排不上：

| 項目 | 目前綁定 | 改成 |
|---|---|---|
| maya-sawa、ty-mail | hostname 10.0.158.183 | label `shared-pvc=true` |
| image-server、PV `image-pv` | hostname 10.0.159.167 | label `shared-pvc-2=true`（PV 的 nodeAffinity 不可改，要刪掉 PV／PVC 重建；Retain，不刪檔案） |
| postgres、redis、jenkins | label `shared-pvc=true` | 不變 |

## 換節點（Basic cluster 沒有 node cycling）

先把 node pool 版本設成目標版本，再一次一台：`kubectl drain` → 主控台刪除該節點 → 等 pool 補上新節點 → 立刻補 label → 確認 Pod 都 Ready，才換下一台。

- 單節點期間只有 1 vCPU，網站會變慢或中斷。
- `postgres` 有 PDB（最多停 1）。block volume 要等舊節點釋放才能掛到新節點。
- 換掉 `shared-pvc-2` 那台後，用 `push-people` 傳回圖片並重產縮圖。
- 1.35 節點映像要用 OKE OL8、build 1367 以上（預設 cgroup v2）。

## 相容性

- `apiserver_requested_deprecated_apis` 沒有任何紀錄。
- ingress-nginx 1.13.1、cert-manager 1.18.2 要在控制面 1.34 之前升級。ingress-nginx 專案已退役，1.15 是涵蓋 1.35 的版本，之後要另規劃替代。

## 驗收

網站、登入、`/tymg` 與 `/tymb` API、圖片、Jenkins build、郵件收信、手動資料庫備份。

## 來源

- <https://docs.oracle.com/en-us/iaas/Content/ContEng/Concepts/contengaboutupgradingclusters.htm>
- <https://docs.oracle.com/en-us/iaas/Content/ContEng/Tasks/contengupgradingk8sworkernode_topic-Upgrading_managed_nodes_to_k8s_135.htm>
- <https://cert-manager.io/docs/releases/>
- <https://github.com/kubernetes/ingress-nginx/blob/main/README.md>
