# push-people：上傳角色圖片與影片到 OKE image-server

本地開發時，常需把 `~/Pictures/images/characters/` 的圖片更新到叢集內供圖的位置。一個縮短指令 `push-people` 可一鍵完成完整流程。

> 新角色圖要先符合規格：見 [CHARACTER_IMAGE_SPEC.md](CHARACTER_IMAGE_SPEC.md)（`scripts/fit_character.py`，AI 指令在 `/palais/character-fit`）。

**供圖架構**：圖片由 `default/image-server`（nginx）pod 提供，掛 PVC `image-pvc` 到 `/images/people`，pod 跑在有 label `shared-pvc-2=true` 的 node（換節點後 IP 會變，用 `kubectl get node -l shared-pvc-2=true` 查）。前端從 `https://tymultiverse.cc/images/people/<name>.png` 取圖。

**`push-people` 做的事（2026-12-10 起：只連一次線、只要一次驗證碼）**：
0. **faststart 預處理**：所有 mp4 先用 `ffmpeg -c copy -movflags +faststart` 重新封裝到 `.faststart/`（不重新編碼），上傳的是處理後的版本
1. **打包**：本機第一層 png + 處理後的 mp4 → 一個 tar（`New-PushTar`，用 Windows 內建 `System32\tar.exe`；檔案先以硬連結放進暫存資料夾，再一次 `tar -c`）
2. **一條 `ssh oke-node` 做完全部**：tar 經 ssh 的標準輸入串流上去（`Send-PushTar`，逐位元組，不經 PowerShell 管線）→ 伺服器解到 `/tmp/_push` 並核對檔名（`Get-PushRemotePrefix`）→ `kubectl cp` 進 `image-server` pod 的 `/images/people/`（**覆蓋同名檔、保留其餘**，非破壞性）→ 在 pod 內列出所有 `*.mp4` 產生 **`pair-videos.json`** → 清 `/tmp`
3. 從公開網址驗證 `pair-videos.json`

```mermaid
sequenceDiagram
  participant PC as 本機 push-people
  participant B as oke-bastion（要驗證碼）
  participant N as oke-node
  PC->>B: 一開始就輸入驗證碼、ssh oke-node 登入
  B->>N: ProxyJump
  N-->>PC: LOGGED IN（人可以離開）
  PC->>PC: ffmpeg faststart、產 320px WebP 縮圖、打包成一個 tar
  PC-->>N: tar 串流（stdin）
  N->>N: 解到 /tmp/_push、核對檔名、上傳原檔
  N->>N: 把成功上傳的 PNG 對應縮圖寫入 PVC 的 thumbs/
  N->>N: 產 manifest、清 /tmp
  N-->>PC: 結果文字
  PC->>PC: 從 tymultiverse.cc 驗證 pair-videos.json
```

### 為什麼只要一次驗證碼

PowerShell 版（2026.12.13-2 起）先問驗證碼，經 `SSH_ASKPASS`（`oke-tunnel-askpass.cmd`）登入，連線在 stdin 上等待，本機再轉檔打包；等待期間靠 `ServerAliveInterval=30` 保持連線。Bash 版尚未改，仍是傳輸時才問。

`oke-node` 在跳板機後面（`ProxyJump oke-bastion`），**每個 `ssh`／`scp` 指令都會重新登入跳板機一次**，跳板機每次都問手機驗證碼（且同一組碼不能重用，要等下一個 30 秒）。舊流程 `scp` + `ssh` 等於兩次登入、兩個碼。Windows 的 OpenSSH 不支援 `ControlMaster` 連線重用，所以改成把上傳與遠端腳本放進同一個 `ssh` 指令。

- **檔名防護**：tar 裡另有 `_push_names.txt`（UTF-8 檔名清單）。伺服器解開後逐一核對，只要有檔名變形（例如語系造成中文亂碼）或數量不符，就整批中止、不搬任何檔，並提示改用舊流程。
- **舊流程備援**：`push-people -Legacy` 仍走 `scp` + `ssh`（兩次驗證碼）。
- **為什麼不用 `tar -r`（追加）**：bsdtar 追加時會重讀封存並弄壞中文檔名（出現 `Can't translate pathname ... to CP437`），所以一律先放進同一個暫存資料夾、一次 `tar -c`。
- **進度顯示**：上傳每 10% 印一行；進 pod 每 10 個檔印一行（含已耗時秒數）。進 pod 是逐檔 `kubectl cp` 並核對大小（每檔最多重試 3 次），檔多時要幾分鐘，沒有進度行就會像卡住。
- **本機自我測試**：`powershell -NoProfile -File scripts\test-push-people.ps1`（不連網、不需驗證碼；用 Git Bash 的 GNU tar 在 `LC_ALL=C` 下當假伺服器，驗證 130+ 檔、中文檔名、二進位內容逐位元組一致，以及檔名不符時會中止）。
- Mac／Linux 的 `push-people.sh` 沒改：OpenSSH 在那邊可用 `ControlMaster` 重用連線。

### 為什麼要 faststart（第 0 步）

MP4 的 `moov` atom（索引）若被寫在檔尾，瀏覽器**必須把整支影片下載完**才能播出第一格。
palais group 頁是 hover 即播，這會直接表現成「滑過去卡住好幾秒」，而且是前端無論怎麼預載都救不回來的。

`-movflags +faststart` 把 `moov` 搬到檔頭，**搭配 `-c copy` 不會重新編碼**，畫質無損、速度接近純複製。

> 前端有內建偵測：palais group 頁按「建立影片快取」時會抽樣檢查，發現非 faststart 會跳警告並在 console 列出檔名。
> 正常流程下不該再看到這個警告 —— 看到就代表有影片不是走 `push-people` 上去的。

### 為什麼要產生 pair-videos.json（第 3 步）

前端 hover 互動影片靠 `A_B.mp4` / `A_B_C.mp4` 這種檔名對應，但 **nginx 沒開目錄列表**，
所以前端只能猜檔名逐一發 HEAD 探測 —— N 個角色要 N(N-1) 次請求（N=50 約 2450 次），慢到不可用；
三人組更是 O(N³)（約 12 萬次），根本不可行。

`pair-videos.json` 就是那份缺席的目錄列表。有了它，前端「建立影片快取」變成**一次 GET**，
成本與角色數、幾人一組完全無關 —— 三人以上的組合也只有這條路走得通。

格式（前端也吃 `{"groups":[["A","B"]]}` 或裸陣列）：

```json
{"files":["Medicis_Kyu.mp4","Sorane_Kristae.mp4","Natsumi_Wavo_Kazuko.mp4"]}
```

> 影片檔名的**第一個名字就是擁有者**，只有他 hover 時會播；第一個底線之後的成員只是內容的一部分。

> **不要用 `rm -rf /images/*` 全清再上傳**（舊 Mac 腳本的做法）——那會刪掉 PVC 內所有圖（含 Fighting/Dancing 變體與影片）。除非你本機真的有「全套」檔案要完整取代，否則用覆蓋模式。
>
> 上傳後前端可能因瀏覽器/CDN 快取看不到新圖，需 hard refresh（Ctrl+Shift+R）。

### 安裝（一次就好）

函式的實作放在 repo 裡（`scripts/push-people.ps1` / `scripts/push-people.sh`），
安裝器只往 profile 加**一行 dot-source**。所以之後改 repo 裡的腳本會直接生效，
不用再回頭改 profile —— 這正是先前「改了文件卻沒生效」的原因。

**PowerShell**

```powershell
powershell -ExecutionPolicy Bypass -File "F:\002-workspace\ty-multiverse\peoplesystem-terraform-oke\scripts\install-push-people.ps1"
. $PROFILE
push-people
```

> ⚠ **腳本更新後要重新載入，否則會跑到舊版。**
> profile 只在**載入當下**讀 `scripts/push-people.ps1`。之後 repo 檔案改了，
> 已開著的視窗仍然是舊的函式 —— 這很難察覺，症狀是「明明改好了卻還是舊行為」。
>
> 每次執行都會先印版本號（例如 `push-people v2026.07.28-4`），
> **貼 log 前先確認版本號是最新的**。不是的話：
>
> ```powershell
> push-people-reload    # 只重載這個腳本
> # 或 . $PROFILE       # 重載整個 profile
> ```

> ⚠ **`. $PROFILE` 這行不能省。**
> `powershell -File ...` 會開一個**子行程**，它定義的函式到不了你現在這個視窗 ——
> 你的視窗仍然是開機時載入的舊版本。不重載的話會看到舊版跑起來（沒有 faststart、
> 沒有 manifest），然後 `pair-videos.json` 依然 404。
>
> **怎麼確認載到新版**：新版第一行印 `[0/3] faststart remux ...`。
> 如果看到 `[1/2] Uploading`，那是舊版，profile 沒重載。

**Git Bash**

```bash
bash "/f/002-workspace/ty-multiverse/peoplesystem-terraform-oke/scripts/install-push-people.sh"
source ~/.bashrc
push-people
```

安裝器會做的事：

- 先備份 profile（`.bak-<時間戳>`）
- **把 profile 裡舊的 inline `function push-people` 註解掉**（用括號配對找出整個函式範圍）。
  同一個檔案裡有兩份定義是陷阱 —— 後載入的那份會無聲勝出，很難察覺
- 把 dot-source 那行移到檔案**最後**，確保 repo 版本永遠最後載入
- 建立不存在的 profile／`~/.bash_profile`，並檢查 ffmpeg 在不在 PATH

可重複執行，不會重複寫入。

### 前提

- `~/.ssh/config` 已定義 `oke-bastion` 與 `oke-node`（含 ProxyJump）：
  ```
  Host oke-bastion
    HostName 140.245.61.250
    User opc
    IdentityFile ~/.ssh/id_ed25519
  
  Host oke-node
    HostName 10.0.0.69
    User opc
    IdentityFile ~/.ssh/id_ed25519
    ProxyJump oke-bastion
  ```
- 已執行安裝器，shell 已載入 `push-people`（見上方「安裝」）

> **注意**：函式定義是 shell 專屬的。Bash 函式（`~/.bashrc`）在 PowerShell 跑不動，反之亦然。
> 若你 Windows 上同時用 PowerShell 和 Git Bash，**兩邊都要各跑一次安裝器**。

### 腳本位置

函式的**唯一來源**是 repo 內的 `scripts/push-people.ps1`（PowerShell 5.1，檔案必須維持純 ASCII）與 `scripts/push-people.sh`（Git Bash / Zsh / Linux）。手動安裝就是在 profile／`~/.bashrc` dot-source 這個檔案；改腳本時記得更新檔內版本號。Git Bash 若無 `~/.bash_profile`，需建立並 `. ~/.bashrc` 以便登入 shell 載入。

### 用法

任何路徑（PowerShell 或 Git Bash）直接執行：
```
push-people
```

會把 `~/Pictures/images/characters/` 內的**第一層** `*.png` 和 `*.mp4`（不含子資料夾如 `characters_padded/`）
處理後上傳並直接搬進 `/images/people`，最後產生 `pair-videos.json`。

### 實作細節

- 只抓第一層 png/mp4，自動忽略子資料夾（含新增的 `.faststart/`）；scp 無 `-r`，不會誤傳遞迴目錄
- **faststart 產物放在 `$src/.faststart/`，不覆蓋原檔** —— 原始素材永遠保持原樣
- 增量處理：`.faststart/X.mp4` 比 `X.mp4` 新就直接沿用，不重跑 ffmpeg。改過的檔案才會重新封裝
- 轉檔失敗時**退回上傳原檔**，不會因為單一壞檔中斷整批
- Bash 版遠端腳本改用 `ssh oke-node bash -s <<'REMOTE'` 餵 stdin。
  舊寫法 `ssh oke-node '...'` 把整段包在單引號裡，遠端腳本內就不能再出現單引號，
  而 manifest 那段的 `printf '{"files":['` 一定要用單引號 → 必須改成 quoted heredoc
- `pair-videos.json` 是從 **pod 內實際的 `ls`** 產生的，不是從本機檔案列表 ——
  所以它反映 PVC 的真實內容（含歷史上傳、非本次帶上去的影片）
- Bash 版用 subshell + `cd`，不改變當前路徑
- 依賴 `~/.ssh/config` 的 `oke-node` 定義，自動走 `ProxyJump oke-bastion` 跳板

### 疑難排解

| 症狀 | 原因 / 處理 |
|---|---|
| `找不到 ffmpeg` | 安裝 ffmpeg 並確認在 PATH。Windows 可用 `winget install Gyan.FFmpeg` |
| 前端仍警告非 faststart | 該影片不是走 `push-people` 上去的。把它放進 `~/Pictures/images/characters/` 重跑一次 |
| 前端 hover 沒影片 | 快取沒建或已過期 —— 到 palais group 頁按「建立影片快取」。有 manifest 的話這是一次 GET，很快 |
| `manifest upload failed` | pod 內 `/images/people` 可能唯讀，或 `kubectl exec` 權限不足。檢查 `kubectl describe pod` |
| 改了影片但前端還是舊的 | CDN/瀏覽器快取。hard refresh，或在 group 頁按「刷新圖片」換時間戳 |

## 單一檔案遷移失敗（2026-11-17，v2026.11.17-1）

曾發生「上傳 231 個、遷移 230 個」，少的那張（DelsaBusiness.png）因為 `kubectl cp` 偶發失敗，錯誤又被 `>/dev/null 2>&1` 吞掉，最後 `/tmp` 被清空，檔案就不見了。現在遷移步驟：

- 每個檔案最多重試 3 次，並用 `kubectl exec ... wc -c` 比對 pod 內的檔案大小，一致才算成功；
- 仍失敗的檔名會印出 `[x] FAILED to migrate`，並**留在 oke-node:/tmp**，不會被清掉，重跑 `push-people` 即可；
- 看到「migrated N」小於「Uploading N」就要留意。

## 開發方法

1. 在 Windows PowerShell 與 Bash 的遠端上傳迴圈中，確認 PNG 寫入後才轉檔。縮圖用本機的 FFmpeg 與 libwebp 產生（OKE 節點沒有 ffmpeg），維持原圖比例及透明背景，寬度上限 320 px。這一步沿用既有 SSH 連線與跳板機 TOTP。
2. 先將 WebP 寫到 PVC 上的暫存檔，再以同目錄 rename 發布到 `/images/people/thumbs/<name>.webp`。失敗會指出檔名並讓遠端步驟回報錯誤。
3. 先以 `python scripts/test-push-thumbnails.py` 測試兩種上傳腳本的遠端分支。測試用真實 FFmpeg 轉透明 PNG，模擬 kubectl，驗證中文檔名、縮圖尺寸、透明度及略過上傳失敗的 PNG 和 MP4。
4. 本機需要有 libwebp 的 ffmpeg。PowerShell 開新視窗或執行 `push-people-reload`，Bash 重新載入腳本。首次執行後檢查日誌中的 thumbnail written，並從公開的 `/images/people/thumbs/<name>.webp` 驗證。既有角色重新執行相同流程即可補做。
