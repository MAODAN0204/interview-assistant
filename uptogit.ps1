cd /d "C:\Users\C.C\Desktop\trans_scrip"

# 1. 初始化 Git 並設定預設分支為 main
git init -b main

# 2. 確認狀態，確保 gemini_key.bin 與 .venv 不會被加入
git status

# 3. 加入專案檔案並建立第一次 commit
git add .gitignore requirements.txt encrypt_key.py interview_assistant.py start_assistant.bat start_assistant_silent.vbs
git commit -m "feat: add DPAPI key encryption, real-time interview assistant, and overlay UI"

# 4. 綁定遠端儲存庫並推送
git remote add origin https://github.com/MAODAN0204/interview-assistant.git
git push -u origin main