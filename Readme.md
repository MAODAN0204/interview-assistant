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