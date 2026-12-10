# 角色圖規格與 AI 建檔流程（fit-character）

角色要在 `/palais/group` 出現，需要兩件事：sheet `memberMain` 有這一列（經 Apps Script 進 DB），以及 image-server 上有 `<name>.png`（`push-people` 上傳）。
這份文件定義圖片規格，以及讓 AI 從「一張站立全身圖」做出符合規格圖片的流程。

給 AI 的完整指令在 `https://tymultiverse.cc/palais/character-fit`（公開但 noindex，因為 AI 無法登入）。
指令內容在前端 `src/scripts/palais/characterFitPrompt.ts`，數字以本 repo 的 `scripts/fit_character.py` 為準；前端測試會比對兩邊常數。

## 規格（2026-12-10 量測現有角色）

| 項目 | 值 | 依據 |
|---|---|---|
| 畫布 | 3478 × 6423 px，透明 PNG | 147／162 張 |
| 腳底 | y = 6328 | 八成落在 6274–6380 |
| 身高 | 身體像素（頭頂→腳底）= 22.67 × heightCm + 259 | 77 張與 sheet 身高比對，相關係數 0.97 |
| 頭部 | 臉寬約 412 px，容許 ±15% | 八成落在 357–459；頭部大小與身高相關只有 0.40，證實大家的頭差不多大 |
| 位置 | 臉置中；武器、道具不算身高 | 頭頂只在臉的寬度範圍內找 |

背景以前看起來是綠色，其實是調色盤中設成透明的顏色（71,112,76，alpha 0）。不透明的只有 `reporter*`、`prison13` 這類非單人全身圖。
照這個比例，畫布最高可放約 268 cm。

## 流程

```mermaid
flowchart TD
  U[使用者：站立全身圖<br/>檔名 中文名（英文或其他資訊）.png] --> A[AI 讀 /palais/character-fit 指令]
  A --> S{sheet memberMain<br/>有這個 name？}
  S -- 有 --> H[讀 heightCm]
  S -- 沒有 --> W[新增 Lily Palais 列<br/>身高體重目測、括號資訊填其他欄]
  W --> H
  H --> E[AI 編輯圖片：補齊全身、去背]
  E --> F[python fit_character.py 圖 --name --height]
  F --> R{exit code}
  R -- 0 --> O[characters/name.png<br/>+ _fit-preview/name.jpg]
  R -- 2 頭身比不合 --> P{看預覽}
  P -- 真的不合 --> E
  P -- 偵測誤判 --> X[加 --allow-off-spec 重跑] --> O
  R -- 3 輸入問題 --> E
  O --> C[使用者檢核預覽]
  C -- OK --> PP[push-people 上傳] --> G[/palais/group 出現/]
```

## 開發方法

- **先量再定規格**：規格不是設計出來的，是從現有 160 張量出來的（透明通道找輪廓、OpenCV Haar 偵測臉、和 sheet 身高做線性回歸）。之後新增大量角色時可重跑量測，調整 `fit_character.py` 常數與前端 `CHARACTER_SPEC`（測試會要求兩邊一致）。
- **身高為硬約束，頭部為檢查**：最初用臉寬縮放，連現有角色自己都對不回去（臉寬 ±12% 的雜訊直接變成身高誤差）。改成依 sheet 身高縮放，再檢查臉寬是否在 ±15% 內。對現有角色：偵測到臉的 78 張中 62 張通過，其餘多為偵測框到頭髮或手。
- **程式負責尺寸，AI 只負責畫**：縮放、擺位、驗收都在腳本裡，結果可重現；AI（GPT）只做補全身、去背、調整身體比例。純色背景腳本可自行去除；照片背景需要 AI 或 `rembg` 去背。
- **不自動上傳**：腳本只寫進 `characters/` 第一層與 `_fit-preview/`（子資料夾不會被 push-people 上傳），已有同名檔需 `--force`，舊檔備份到 `_fit-backup/`。

## 測試

```bash
python -m unittest scripts/test_fit_character.py      # 目標計算、去背、Ann.png 回歸（需本機角色圖）
# 前端：tests/palais/characterFitPrompt.test.ts（指令內容、與 fit_character.py 常數一致）
```

依賴：`python -m pip install pillow numpy opencv-python`（去照片背景另需 `rembg[cpu]`）。
