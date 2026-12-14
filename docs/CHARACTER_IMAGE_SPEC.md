# 角色圖規格與 AI 建檔流程（fit-character）

角色要在 `/palais/group` 出現，需要兩件事：sheet `memberMain` 有這一列（經 Apps Script 進 DB），以及 image-server 上有 `<name>.png`（`push-people` 上傳）。
這份文件定義圖片規格，以及讓 AI 從「一張站立全身圖」做出符合規格圖片的流程。

給 AI 的完整指令在 `https://tymultiverse.cc/palais/character-fit`（公開但 noindex，因為 AI 無法登入）。
指令內容在前端 `src/scripts/palais/characterFitPrompt.ts`，數字以本 repo 的 `scripts/fit_character.py` 為準；前端測試會比對兩邊常數。

鞋高基準＝鞋底約 2.5 cm 的平底鞋（多數既有立繪）：赤腳或只穿襪 −2.5，平底鞋／樂福鞋／涼鞋 0，厚底運動鞋或靴子 +1～+2，5 cm 高跟 +2.5，10 cm 高跟 +7.5，上下限 ±15。用過的值存在角色資料夾 `_fit-record/<name>.json`，重跑時不給參數就沿用。

## 規格（2026-12-10 以臉部特徵點量測現有角色）

| 項目 | 值 | 依據 |
|---|---|---|
| 畫布 | 3478 × 6423 px，透明 PNG | 147／162 張 |
| 腳底 | y = 6328 | 八成落在 6274–6380 |
| 身高 | 眼睛→鞋底 = 21.17 × (heightCm + shoe_delta_cm) + 189 px | heightCm 為赤腳身高，鞋高差以既有立繪為基準 |
| 頭部 | 眼睛→下巴 = 0.513 × heightCm + 168 px，**容差 1 px** | 87 張；高的人頭較大（Azusa 222 cm 最大 330 px） |
| 位置 | 雙眼中點置中 | 頭髮、兜帽、帽子、武器、道具都不算 |

量測用 MediaPipe Face Landmarker（468 點；33／263 眼角、152 下巴），140／149 張偵測得到。
早期版本用 OpenCV Haar 臉框與「最高的非透明像素」當頭頂，會把頭髮、兜帽算進去（李宇晴的兜帽讓她被縮小），已淘汰。

**頭部由腳本精確修正**：依身高縮放後，頭部若不等於目標，腳本以下巴為錨點、往脖子平滑淡出地縮放頭部，再量一次，直到誤差 ≤ 1 px（特徵點精度）。差距超過 ±25% 視為原圖比例錯誤，要求重新生成。
例：許雅涵 163 cm 原圖頭 283 px → 252 px（×0.883）；李宇晴 158 cm 原圖 230 px → 249 px（×1.078）。

背景以前看起來是綠色，其實是調色盤中設成透明的顏色（71,112,76，alpha 0）。不透明的只有 `reporter*`、`prison13` 這類非單人全身圖。

## 流程

```mermaid
flowchart TD
  U[使用者：站立全身圖<br/>檔名 中文名（英文或其他資訊）.png] --> A[AI 讀 /palais/character-fit 指令]
  A --> S{sheet memberMain<br/>有這個 name？}
  S -- 有 --> H[讀 heightCm]
  S -- 沒有 --> W[新增 Lily Palais 列<br/>身高體重目測、括號資訊填其他欄]
  W --> H
  H --> E[AI 編輯圖片：補齊全身、去背]
  E --> F[輸入赤腳身高與相對鞋高差]
  F --> M[依赤腳身高加鞋高差縮放眼睛到鞋底]
  M --> K{頭部 = 身高目標？}
  K -- 否，差距 ≤25% --> HR[腳本縮放頭部<br/>錨點下巴] --> M
  K -- 是 --> O[characters/name.png<br/>+ _fit-preview/name.jpg]
  K -- 差距 >25% / 無臉 / 背景不對 --> E
  O --> C[使用者檢核預覽]
  C -- OK --> PP[push-people 上傳] --> G[/palais/group 出現/]
  W --> T[Apps Script autoSyncPeople<br/>每 10 分鐘比對 memberMain 雜湊] --> DB[(people DB)] --> G
```

## sheet → DB 自動同步

`apps-script/PeopleAutoSync.gs`（放進 Apps Script 專案 people-statistics，與 People.gs 同專案）。
時間觸發每 10 分鐘讀 `memberMain` 算 SHA-256，內容有變才呼叫既有的 `syncPeople()`（依 name upsert，不會 delete-all）；失敗不存雜湊，下一輪自動重試。
不用 onEdit／onChange：AI 透過 Sheets API 寫入的列不會觸發這兩種觸發器。
安裝：把檔案貼進專案，於編輯器執行一次 `installPeopleAutoSync()` 並授權；移除用 `uninstallPeopleAutoSync()`。

武器同樣方式：`apps-script/WeaponAutoSync.gs` 比對 `weaponMain`，有變才呼叫 `syncWeapons()`（定義在線上專案的 `Weapon.gs`）。
安裝執行 `installWeaponAutoSync()`，移除用 `uninstallWeaponAutoSync()`。
HTTP 202（已收下、處理中）視為成功；後端之後才失敗的話要手動重跑。
測試：`node --test apps-script/WeaponAutoSync.test.cjs`。

線上狀態（2026-12-14）：`autoSyncPeople`、`autoSyncWeapons` 兩個時間觸發器已安裝。
另有在介面上手動建立、不在程式裡的 `syncPeople`／`syncWeapons`「On edit」觸發器：手改試算表時立即觸發，API 寫入不會。

```mermaid
flowchart LR
  S[weaponMain 分頁] --> T[autoSyncWeapons<br/>每 10 分鐘比對雜湊]
  T -- 有變 --> W[syncWeapons] --> DB[(weapon DB)]
  T -- 沒變 --> N[不送出]
```

## 開發方法

- **逐雙鞋補正（2026-12-13）**：87 張立繪的回歸已混入既有鞋高。用 `--shoe-delta-cm` 輸入這雙鞋相對該基準的有效增高差，支持正負值。相近或沒有可靠依據時用 0，並回報估值依據；既有呼叫省略參數時沿用原基準。赤腳身高繼續決定眼睛到下巴，鞋底保持在固定地面線。先測正、負、零與無效差值，再由 CLI 產出預覽檢核，沿用使用者核准後的上傳流程與既有憑證。

- **先量再定規格**：規格是從現有角色量出來的（透明通道找腳底、MediaPipe 特徵點找眼睛與下巴、和 sheet 身高做線性回歸）。新增大量角色後可重跑量測，調整 `fit_character.py` 常數與前端 `CHARACTER_SPEC`（測試會要求兩邊一致）。
- **用眼睛與下巴，不用輪廓**：輪廓頂端會包含頭髮、兜帽、帽子、武器；眼睛到腳底與身高的相關從 0.97 提升到 0.995。
- **頭部跟身高成比例、誤差 0**：使用者規則是頭部依身高對應而非固定大小；百分比容許值被否決，改成腳本自動把頭修到目標值。AI 只負責補全身與去背，尺寸全在程式內，結果可重現。
- **不自動上傳**：腳本只寫進 `characters/` 第一層與 `_fit-preview/`（子資料夾不會被 push-people 上傳），已有同名檔需 `--force`，舊檔備份到 `_fit-backup/`。

## 測試

```bash
python -m unittest scripts/test_fit_character.py   # 目標計算、去背、Hitomi 回歸、兜帽不算身高；HSU_CUT=<圖> 另測頭部自動修正
# 前端：tests/palais/characterFitPrompt.test.ts（指令內容、與 fit_character.py 常數一致）
```

依賴：`python -m pip install pillow numpy opencv-python mediapipe`（模型首次執行自動下載到 `~/.cache/ty-character-fit/`；去照片背景另需 `rembg[cpu]`）。
