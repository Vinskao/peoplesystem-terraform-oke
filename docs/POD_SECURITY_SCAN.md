# OKE 每月 Pod 映像弱點掃描

每月 1 日 04:00（Asia/Taipei）盤點所有 namespace 當下存在的 Pod，包含 init 與 ephemeral 容器。以執行中的映像 digest 去重，掃描套件的已知 CVE。對只有 config ID 的容器，從登錄檔掃描宣告的映像並比對 config ID。找不到 digest、登錄檔拒絕存取或掃描失敗時，列為覆蓋缺口。臺北時間每月結果由 Telegram 發送，Job 日誌保留逐映像明細。

```mermaid
flowchart LR
    Schedule[OKE CronJob] --> Inventory[列出全叢集 Pods]
    Inventory --> Scan[Trivy 掃描映像並核對身分]
    Scan --> Logs[Job 日誌記錄 CVE 和覆蓋缺口]
    Scan --> Telegram[Telegram 寄送摘要]
```

## 開發方法

1. 使用只允許跨 namespace 列出 Pods 的專用 ServiceAccount。Job 讀取 `telegram-notify` 、`dockerhub-credentials` 與 `ghcr-credentials` 三個既有 Secret，避免授予讀取其他 Secrets 的 API 權限。Trivy 只讀一份登入設定，所以掃描前先把兩個倉庫的設定合成一份放在暫存區。
2. 先測映像身分、init 與 ephemeral 容器、未啟動容器和 CVE 去重，再實作掃描。以 `python -m unittest discover -s pod-security-scan` 執行。
3. 現有 OKE 工作節點均為 Linux ARM64。Job 固定使用這個平台，增加其他 CPU 架構前應按 Pod 所在節點選取掃描平台。
4. 使用 `kubectl apply --dry-run=server -k pod-security-scan` 驗證，再以 `kubectl apply -k pod-security-scan` 部署。手動驗收以 `kubectl -n default create job --from=cronjob/pod-security-scan pod-security-scan-smoke` 觸發，查看 Job 日誌最後一行的通知與覆蓋狀態。
5. 叢集停機期間 Job 無法執行。規模為零的 workload 沒有 Pod 供盤點。完整輸出會隨 Kubernetes Job 和容器日誌回收，需長期留存時應走既有集中日誌。每次掃描無法從登錄檔取回的映像會留在缺口清單。
