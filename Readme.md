

### `README.md`

```markdown
# Real-Time Interview Assistant（即時面試翻譯與回答逐字稿助手）

專為 Windows 系統設計的即時面試輔助工具，透過 WASAPI Loopback 擷取系統音訊（如面試會議、影片），使用 `faster-whisper` 進行本機語音轉錄，並呼叫 Gemini API 完成**即時繁體中文翻譯**與**面試回答逐字稿生成（繁中回答思路 + 可直接開口的英文口語逐字稿）**。

## 主要功能

* **系統音訊即時擷取**：透過 `PyAudioWPatch`（WASAPI Loopback）監聽輸出音訊，支援動態停頓斷句與題目結束偵測。
* **雙區固定置頂視窗（Always-on-Top Overlay）**：
  * **上方區塊（最新考官翻譯）**：固定覆蓋顯示最新一句英文原文與繁體中文翻譯，不累積捲動。
  * **下方區塊（最新 AI 回答逐字稿）**：考官停頓結束提問或按下「立即生成回答」／終端機 `Enter` 後自動生成並固定顯示最新回答，不被後續新字幕洗掉。
* **本機金鑰安全儲存**：使用 Windows DPAPI 將 Gemini API Key 加密存為 `gemini_key.bin`，避免在程式碼中硬編碼明文金鑰。
* **支援背景無視窗啟動**：提供 `start_assistant_silent.vbs` 搭配 `pythonw.exe` 啟動，不顯示多餘的命令提示字元視窗。

## 專案檔案說明

| 檔案名稱 | 說明 |
| :--- | :--- |
| `interview_assistant.py` | 主程式（音訊擷取、Whisper 辨識、Gemini 翻譯與回答生成、雙區置頂 UI） |
| `encrypt_key.py` | 使用 Windows DPAPI 加密金鑰並產生 `gemini_key.bin` |
| `requirements.txt` | Python 相依套件清單 |
| `start_assistant_silent.vbs` | 無視窗背景啟動腳本（呼叫 `.venv\Scripts\pythonw.exe`） |
| `run_debug.bat` | 除錯啟動腳本（將終端機輸出與錯誤記錄至 `run.log`） |
| `uptogit.ps1` | PowerShell Git 更新與推送輔助腳本 |
| `.gitignore` | 排除 `.venv/`、`gemini_key.bin` 與暫存記錄檔 |

## 部署與安裝步驟

### 1. 取得程式碼與建立虛擬環境

```powershell
git clone [https://github.com/MAODAN0204/interview-assistant.git](https://github.com/MAODAN0204/interview-assistant.git)
cd interview-assistant

python -m venv .venv
.\.venv\Scripts\activate.bat
pip install --upgrade pip
pip install -r requirements.txt

```

### 2. 加密產生 Gemini API 金鑰檔（`gemini_key.bin`）

在已啟用 `.venv` 的終端機執行：

```powershell
python encrypt_key.py

```

依提示輸入 Gemini API Key 後按 `Enter`，會在同目錄產生加密後的 `gemini_key.bin`。

> **注意**：`gemini_key.bin` 採用 Windows DPAPI 加密，綁定目前的 Windows 使用者與機器；若部署到另一台電腦或不同帳號，請在目標機器重新執行一次 `python encrypt_key.py`。

## 使用方式

### 方式一：背景無視窗啟動（正式使用建議）

直接雙擊 `start_assistant_silent.vbs`，會在背景呼叫 `.venv\Scripts\pythonw.exe interview_assistant.py` 並開啟置頂字幕視窗。

### 方式二：終端機啟動（除錯或查看完整日誌）

```powershell
.\.venv\Scripts\python.exe interview_assistant.py

```

或執行 `run_debug.bat` 將執行過程與錯誤輸出至 `run.log`。

### 提詞觸發與視窗操作

* **自動觸發**：考官講完題目並停頓達 `QUESTION_END_PAUSE`（預設 `1.2` 秒）後，自動於背景生成最新回答逐字稿。
* **手動立即觸發**：點擊置頂視窗上的 **「立即生成回答」** 按鈕，或在終端機按下 `Enter`，可立即針對目前累積的題目生成回答。
* **重置畫面**：點擊置頂視窗上的 **「重置顯示」** 清空上下兩區目前顯示內容。
* **結束程式**：關閉置頂視窗（`X`）或在終端機按 `Ctrl + C`。

## 常見設定調整（`interview_assistant.py` 頂部設定區）

* `OVERLAY_MODE`：`True` 開啟雙區置頂視窗；`False` 僅在終端機輸出。
* `OVERLAY_WIDTH` / `OVERLAY_HEIGHT` / `OVERLAY_ALPHA`：調整置頂視窗寬度、高度與透明度（`0.3` ~ `1.0`）。
* `MODEL_SIZE` / `DEVICE` / `COMPUTE_TYPE`：調整 Whisper 模型大小（如 `small.en`、`base.en`）與運算裝置（`cpu` / `int8` 或 `cuda` / `float16`）。
* `QUESTION_END_PAUSE`：考官停頓幾秒後視為講完一題（講話停頓較久可調高至 `1.6` ~ `2.0`）。
* `CANDIDATE_PROFILE`：調整個人經歷摘要，讓產生的回答逐字稿更貼合目標職缺。

## 常見問題排查

1. **找不到有效金鑰（`gemini_key.bin`）**：確認專案根目錄已存在 `gemini_key.bin`，或已設定 `GEMINI_API_KEY` 環境變數。
2. **雙擊 `.vbs` 出現編碼錯誤（`800A0408`）**：請確認 `start_assistant_silent.vbs` 以 UTF-8（無 BOM）或 ANSI 儲存，且不包含非預期字元。
3. **雙擊 `.vbs` 沒看到視窗或閃退**：先執行 `run_debug.bat` 查看 `run.log` 中的詳細錯誤訊息，確認 `.venv` 套件完整且 `OVERLAY_MODE = True`。
4. **Git 推送前資安檢查**：送出 commit 前請務必確認 `git status` 未包含 `gemini_key.bin`、`.env` 或明文 API Key。

```

---

### 存檔與加入 Git 步驟

1. 將上方內容存為專案根目錄的 `README.md`。
2. 在 PowerShell 執行以下指令將 `README.md` 加入版本控制並推送：
   ```powershell
   git add README.md
   git commit -m "docs: add deployment and usage guide in README.md"
   git push

```