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

備份與還原做法見技能 `oke-backup-restore`。2026-12-07 已完成：

- SSO：雲端備份＋`F:\backup\keycloak-postgres-20261207.sql.gz`，還原到暫時資料庫比對一致。
- 圖片：`F:\backup\oke-images-people-20261207.tar`。郵件：`F:\backup\oke-mail-20261207.tar`。
- 解除節點 IP 綁定：maya-sawa、ty-mail 用 label `shared-pvc=true`；image-server、`image-pv`、cluster-watch 用 `shared-pvc-2=true`；postgres、redis、jenkins 原本就用 `shared-pvc`。

升級當天重做一次 SSO 與資料庫備份。

## 換節點（Basic cluster 沒有 node cycling）

先把 node pool 版本設成目標版本，再一次一台：`kubectl drain` → 主控台刪除該節點 → 等 pool 補上新節點 → 立刻補 label → 確認 Pod 都 Ready，才換下一台。

- **郵件**：主網域走 K8s 管理的 NLB，不用手動改。換掉郵件所在節點時要先打包 `/var/lib/ty-mail`、新節點啟動郵件前還原（做法見技能 `oke-backup-restore`）。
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

## 執行紀錄

- 2026-12-07：控制面 1.30.1 → 1.31.10 → 1.32.10 → 1.33.10 完成，各版之後網站、API、圖片、SSO、maya-sawa 皆 200，工作負載全部 Ready。節點仍為 1.30.1（下一步換節點）。
- 2026-12-07：第一輪換節點 1/2。10.0.159.167 → 10.0.157.87（v1.33.10、OL 8.10 build 1699）。drain 前停 jenkins 與 ty-mail（另一台 CPU 只剩 300m），否則排不下；補 label `shared-pvc-2=true` 後用 tar 還原圖片 548 檔。中斷約 5–10 分鐘（單機 1 vCPU 拉映像與啟動慢，Keycloak 啟動 160 秒）。刪節點時「Decrease node pool size」保持關閉。
- 2026-12-07：第一輪換節點 2/2。10.0.158.183 → 10.0.149.91（v1.33.10），補 label `shared-pvc=true`，郵件 hostPath 用暫時 Pod 打包與還原（`F:ackup\oke-mail-hostpath-20261207.tar`）。郵件主網域 `mx.tymultiverse.cc` 走 K8s 管理的 NLB 140.245.50.88，換節點後自動更新，SMTP 探測 220／250，不需手動改。舊網域 `mx.peoplesystem.tatdvsonorth.com` 指向的手動 listener `TY-MAIL-25`（140.245.52.231:25）已拒絕連線（cloud-controller 調和時移除）；要恢復舊網域收信，把 Hostinger 的 A 記錄改為 140.245.50.88。
- 2026-12-07：ingress-nginx 1.13.1 → 1.15.1（chart 4.15.1）、cert-manager 1.18.2 → 1.19.6 → 1.20.5，皆用 `helm upgrade --reset-then-reuse-values`。ingress 必須加 `--set controller.service.loadBalancerIP=null`：舊 values 寫 140.245.53.95，實際是 140.245.52.231，不拿掉可能讓 LB 重建。**不要 `helm rollback` ingress-nginx 到舊 revision**（會帶回舊 IP）。四張憑證 Ready，舊設定存在管理主機 `~/upgrade-1207/`。
- 2026-12-07：控制面 1.33.10 → 1.34.10 完成，端點全 200。1.34 在支援範圍內（主控台「不支援」警告消失）。1.35 與第二輪換節點待做。
- 2026-12-07：控制面 1.34.10 → 1.35.2 完成（主控台要選完整修訂版號）。node pool 已設為 1.35.2（OL 8.10 build 1820）；兩台節點仍為 1.33.10，待 Jenkins 閒置、使用者同意後再換。升級做法整理在技能 `oke-upgrade`。
- 2026-12-08：第二輪換節點完成，10.0.157.87 → 10.0.155.196、10.0.149.91 → 10.0.155.165，兩台 v1.35.2（OL 8.10 build 1820）。`10.0.155.196` 帶 `shared-pvc=true`，`10.0.155.165` 帶 `shared-pvc-2=true`。**1.35 節點的 CRI-O 拒絕簡寫映像名稱**（`ImageInspectError: short name mode is enforcing`），叢集工作負載與各專案 Jenkinsfile／yaml 已改為 `docker.io/...` 完整名稱。端點全 200、郵件 220／250。
