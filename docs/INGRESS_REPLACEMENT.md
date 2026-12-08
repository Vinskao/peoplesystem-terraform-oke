# ingress-nginx 替代方案選型

日期：2026-12-08。狀態：**建議案，尚未安裝任何新元件**。ingress-nginx 已於 2026 年 3 月退役，目前的 1.15.1 可繼續運作，但不再有安全修補。

## 建議

**先換成 Traefik（ingress-nginx 相容 provider）。Envoy Gateway 列為之後走 Gateway API 時的選項。**

理由是這個叢集的限制：兩台 1 vCPU 節點，CPU request 已用 78%／80%（每台剩約 165–180m），只有一個人維運。

| 項目 | Traefik 3.8（chart 43.1.0） | Envoy Gateway 1.10.0 |
|---|---|---|
| Kubernetes 1.35 | 實作前再核對支援表 | 官方矩陣 1.34–1.37 |
| 元件與預設 request | 一個 Pod；chart 未設，由我們指定 | 控制器 100m/256Mi＋proxy 100m/512Mi（可調低） |
| 現有 22 個 Ingress | 可沿用，用到的 annotations 在相容清單內 | 全部改寫成 HTTPRoute 與 policy |
| 長期方向 | 之後可再改用 Gateway API | Gateway API 原生 |

若願意一次改寫路由、換取原生 Gateway API，選 Envoy Gateway 也成立；要先把 proxy request 調低並確認 Jenkins 建置仍排得下。

## 現況盤點（唯讀）

- 入口：LB `140.245.52.231`（80、443）。郵件 25 另走 NLB `140.245.50.88`，不受影響。
- 網域：`tymultiverse.cc`、`peoplesystem.tatdvsonorth.com`。
- 用到的 annotations：`ssl-redirect`、`proxy-body-size`（0、30m、50m、1024m）、`proxy-*-timeout`（最長 1800 秒）、`proxy-request-buffering: off`、`proxy-buffer-size`、`proxy-buffers-number`、`use-forwarded-headers`、`rewrite-target`、`use-regex`、`permanent-redirect`。沒有 snippet 類。
- cert-manager 的 HTTP-01 solver 指定 `ingressClassName: nginx`。
- **5432 已於 2026-12-08 從公網移除**（Service port 與 `tcp-services`）。移除前查過：ingress 日誌約 10 小時內沒有 TCP 連線、資料庫連線都來自 Pod、本機用量同步連 `localhost`。需要從外部連資料庫時用 `ssh oke-node` 通道。復原檔在管理主機 `~/upgrade-1207/*.before-5432.yaml`。

## 驗證項目

1. TLS 與兩個網域的轉址。
2. Keycloak 登入、登出回呼。
3. Jenkins webhook 與舊網域的 agent 路徑。
4. Maya 大檔上傳（1 GiB 上限、不緩衝）與 30 分鐘長請求。
5. `/api/market/portfolio` 的 rewrite 與認證。
6. `/(?-i:tymb/health-data/workout-tcx)$` 的大小寫敏感比對與 30m 上限（注意 Traefik 的 request buffering 預設與 nginx 相反）。
7. cert-manager 續期。

## 切換方式

```mermaid
flowchart LR
  A[裝 Traefik，只開 ClusterIP] --> B[在叢集內帶 Host 跑驗證項目]
  B --> C{入口怎麼接}
  C -->|可接受第二個 LB| D[新 LB，分網域切 DNS，舊 LB 保留]
  C -->|不加 LB| E[維護時段改現有 Service 指向，保留 IP]
  D --> F[驗收、DNS 回切演練後移除 nginx]
  E --> F
```

**待確認：第二個 Load Balancer 的費用。** Always Free 只含一個 10 Mbps flexible LB；現有 LB 的形狀與帳單要在 OCI 主控台看過才能決定走哪條。走「不加 LB」那條時，新舊 Pod 要在同一 namespace 才能由現有 Service 選到。

## 來源

- <https://gateway.envoyproxy.io/news/releases/matrix/>
- <https://doc.traefik.io/traefik/migrate/nginx-to-traefik/>
- <https://doc.traefik.io/traefik/reference/install-configuration/providers/kubernetes/kubernetes-ingress-nginx/>
- <https://cert-manager.io/docs/configuration/acme/http01/>
- <https://docs.cloud.oracle.com/iaas/Content/FreeTier/resourceref.htm>
