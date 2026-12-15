import ctypes
import ctypes.wintypes
import os
import queue
import re
import threading
import time
import tkinter as tk
from pathlib import Path
import numpy as np
import pyaudiowpatch as pyaudio
from faster_whisper import WhisperModel
from google import genai

# ================= 主程式設定區 =================
MODEL_SIZE = "small.en"       # 英文建議 "small.en" 或 "base.en"；多語可改 "small"
DEVICE = "cpu"                # 有 NVIDIA 顯卡且已裝 CUDA 可改 "cuda"
COMPUTE_TYPE = "int8"         # CPU 建議 "int8"，GPU 可改 "float16"
SOURCE_LANG = "en"
TARGET_LANG = "繁體中文"

# 置頂字幕視窗設定（上下雙區固定顯示）
OVERLAY_MODE = True           # True: 顯示螢幕置頂雙區視窗；False: 僅終端機輸出
OVERLAY_WIDTH = 820
OVERLAY_HEIGHT = 360
OVERLAY_ALPHA = 0.93          # 視窗透明度（0.3 ~ 1.0）

MIN_SPEECH_SECONDS = 1.2      # 最少累積幾秒語音才允許因停頓送出
SILENCE_HANG_SECONDS = 0.5    # 句中短停頓（即時翻譯用）
QUESTION_END_PAUSE = 1.2      # 考官講完題目後的停頓秒數（觸發生成回答逐字稿）
MAX_CHUNK_SECONDS = 6.0       # 連續講話不間斷的最長切片秒數

SILENCE_THRESHOLD = 0.024     # 語音振幅門檻
MIN_TEXT_LEN = 3
COOLDOWN_SECONDS = 0.35
MAX_QUEUE_ITEMS = 4
GEMINI_MODEL = "gemini-3.5-flash-lite"

# 密文金鑰檔路徑（由 encrypt_key.py 產生）
KEY_FILE = Path(__file__).with_name("gemini_key.bin")

# 個人背景摘要
CANDIDATE_PROFILE = (
    "IT Infrastructure & MIS Engineer with 6+ years of experience managing "
    "Linux/Windows servers, VMware ESXi/vCenter, FortiGate firewalls, VLANs, "
    "Active Directory, DNS/DHCP, NAS/Veeam backups, ERP systems, and Python/PowerShell automation."
)

# 領域專有名詞提示
DOMAIN_PROMPT = (
    "IT infrastructure, system administration, network engineering, cloud, "
    "latency, throughput, bandwidth, failover, high availability, load balancing, "
    "firewall, ACL, VLAN, subnet, routing, DNS, DHCP, VPN, Active Directory, "
    "Linux, Windows Server, virtualization, VMware, ESXi, vCenter, hypervisor, "
    "container, Docker, Kubernetes, storage, SAN, NAS, Veeam, RAID, backup, "
    "RPO, RTO, SLA, monitoring, observability, root cause analysis, bottleneck, "
    "security, zero trust, IAM, troubleshooting."
)

HALLUCINATION_BLACKLIST = {
    "thank you.",
    "thanks for watching.",
    "thank you for watching.",
    "subscribe",
    "you",
    ".",
}
# ================================================


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


crypt32 = ctypes.windll.crypt32
kernel32 = ctypes.windll.kernel32

audio_queue: queue.Queue[bytes] = queue.Queue()
process_queue: queue.Queue[tuple[np.ndarray, bool]] = queue.Queue(maxsize=MAX_QUEUE_ITEMS)
answer_queue: queue.Queue[str] = queue.Queue(maxsize=2)
# UI 事件格式：(event_type, payload)
# event_type 可為 "status" | "subtitle" | "answer_loading" | "answer" | "error"
ui_queue: queue.Queue[tuple[str, str]] = queue.Queue()
manual_trigger_event = threading.Event()
stop_event = threading.Event()


def emit_ui(kind: str, payload: str, console_msg: str | None = None) -> None:
    """同時輸出至終端機並推送至置頂雙區視窗"""
    print(console_msg if console_msg is not None else payload, flush=True)
    if OVERLAY_MODE:
        try:
            ui_queue.put_nowait((kind, payload))
        except queue.Full:
            pass


def decrypt_dpapi(cipher_bytes: bytes) -> str:
    """使用 Windows DPAPI 解密二進位密文"""
    in_buf = ctypes.create_string_buffer(cipher_bytes, len(cipher_bytes))
    in_blob = DATA_BLOB(
        len(cipher_bytes), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte))
    )
    out_blob = DATA_BLOB()

    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError(
            "DPAPI 解密失敗，請確認是否為同一 Windows 使用者或重新執行 encrypt_key.py"
        )

    try:
        raw_plain = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return raw_plain.decode("utf-8").strip()
    finally:
        kernel32.LocalFree(out_blob.pbData)


def get_gemini_client() -> genai.Client:
    """優先從 gemini_key.bin 解密讀取金鑰，若無則退回檢查環境變數 GEMINI_API_KEY"""
    api_key = ""
    if KEY_FILE.exists():
        api_key = decrypt_dpapi(KEY_FILE.read_bytes())
    if not api_key:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            f"找不到有效金鑰。請先執行 encrypt_key.py 產生 {KEY_FILE.name}，"
            "或設定 GEMINI_API_KEY 環境變數。"
        )
    return genai.Client(api_key=api_key)


def push_latest_audio(item: tuple[np.ndarray, bool]) -> None:
    """佇列滿時丟棄最舊音訊片段，但保留 turn_end 訊號"""
    if process_queue.full():
        try:
            _, old_end = process_queue.get_nowait()
            if old_end and not item[1]:
                item = (item[0], True)
        except queue.Empty:
            pass
    try:
        process_queue.put_nowait(item)
    except queue.Full:
        pass


def push_latest_question(question_text: str) -> None:
    """只保留最新一題待生成回答的問題"""
    if answer_queue.full():
        try:
            answer_queue.get_nowait()
        except queue.Empty:
            pass
    try:
        answer_queue.put_nowait(question_text)
    except queue.Full:
        pass


def resample_to_16k(samples_f32: np.ndarray, orig_rate: int) -> np.ndarray:
    """將音訊重採樣至 Whisper 所需的 16000Hz"""
    if orig_rate == 16000 or len(samples_f32) == 0:
        return samples_f32.astype(np.float32)
    num_target = int(len(samples_f32) * 16000 / orig_rate)
    return np.interp(
        np.linspace(0, len(samples_f32), num_target, endpoint=False),
        np.arange(len(samples_f32)),
        samples_f32,
    ).astype(np.float32)


def capture_system_audio() -> None:
    """透過 WASAPI Loopback 擷取系統音訊，區分短停頓（字幕）與長停頓（問句結束）"""
    with pyaudio.PyAudio() as p:
        try:
            wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
        except OSError:
            emit_ui("error", "[錯誤] 此系統不支援 WASAPI（僅支援 Windows）。")
            stop_event.set()
            return

        default_speakers = p.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
        if not default_speakers.get("isLoopbackDevice", False):
            for loopback in p.get_loopback_device_info_generator():
                if default_speakers["name"] in loopback["name"]:
                    default_speakers = loopback
                    break
            else:
                emit_ui("error", "[錯誤] 找不到對應的 Loopback 音訊裝置。")
                stop_event.set()
                return

        sample_rate = int(default_speakers["defaultSampleRate"])
        channels = max(1, int(default_speakers["maxInputChannels"]))
        frames_per_buffer = 1024

        min_speech_samples = int(sample_rate * MIN_SPEECH_SECONDS)
        max_chunk_samples = int(sample_rate * MAX_CHUNK_SECONDS)

        emit_ui(
            "status",
            f"監聽中：{default_speakers['name']}（停頓 {QUESTION_END_PAUSE}s 自動生成回答）",
            f"[音訊] 監聽中：{default_speakers['name']} ({sample_rate}Hz, {channels}ch)",
        )

        def callback(in_data, frame_count, time_info, status):
            if not stop_event.is_set():
                audio_queue.put(in_data)
            return (in_data, pyaudio.paContinue)

        try:
            stream = p.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=sample_rate,
                frames_per_buffer=frames_per_buffer,
                input=True,
                input_device_index=default_speakers["index"],
                stream_callback=callback,
            )
        except Exception as e:
            emit_ui("error", f"[錯誤] 無法開啟音訊串流：{e}")
            stop_event.set()
            return

        speech_buffer: list[np.ndarray] = []
        speech_samples = 0
        has_voice = False
        last_voice_time: float | None = None
        pending_turn_end = False

        def flush_buffer(is_turn_end: bool) -> None:
            nonlocal speech_buffer, speech_samples, has_voice
            if speech_samples > 0 and has_voice:
                merged = np.concatenate(speech_buffer).astype(np.float32) / 32768.0
                push_latest_audio((resample_to_16k(merged, sample_rate), is_turn_end))
            elif is_turn_end:
                push_latest_audio((np.array([], dtype=np.float32), True))
            speech_buffer = []
            speech_samples = 0
            has_voice = False

        def check_silence_timeout(now: float) -> None:
            nonlocal pending_turn_end
            if last_voice_time is None:
                return
            silence_dur = now - last_voice_time
            if (
                has_voice
                and speech_samples >= min_speech_samples
                and silence_dur >= SILENCE_HANG_SECONDS
            ):
                is_long_pause = silence_dur >= QUESTION_END_PAUSE
                flush_buffer(is_turn_end=is_long_pause)
                if is_long_pause:
                    pending_turn_end = False
            elif (
                not has_voice
                and pending_turn_end
                and silence_dur >= QUESTION_END_PAUSE
            ):
                pending_turn_end = False
                flush_buffer(is_turn_end=True)

        with stream:
            stream.start_stream()
            while not stop_event.is_set():
                try:
                    raw_data = audio_queue.get(timeout=0.15)
                    samples = np.frombuffer(raw_data, dtype=np.int16)
                    if channels > 1:
                        samples = samples.reshape(-1, channels).mean(axis=1)

                    peak_amp = float(np.max(np.abs(samples))) / 32768.0
                    now = time.monotonic()

                    if peak_amp >= SILENCE_THRESHOLD:
                        has_voice = True
                        pending_turn_end = True
                        last_voice_time = now
                        speech_buffer.append(samples)
                        speech_samples += len(samples)
                    else:
                        if has_voice:
                            speech_buffer.append(samples)
                            speech_samples += len(samples)
                        check_silence_timeout(now)

                    if has_voice and speech_samples >= max_chunk_samples:
                        flush_buffer(is_turn_end=False)

                except queue.Empty:
                    check_silence_timeout(time.monotonic())


def clean_stutter_and_noise(text: str) -> str:
    """清理結巴連發字元與多餘空白"""
    cleaned = re.sub(r"\b([A-Za-z]-?\s+){3,}", "", text)
    cleaned = re.sub(r"\b(\w+)(\s+\1){2,}\b", r"\1", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def is_likely_hallucination(text: str) -> bool:
    """過濾極短片段、黑名單幻覺與高比例單字元雜訊"""
    low = text.strip().lower()
    if len(low) < MIN_TEXT_LEN:
        return True
    if low in HALLUCINATION_BLACKLIST:
        return True
    tokens = low.split()
    if tokens:
        short_or_dash = sum(1 for tok in tokens if len(tok.strip("-")) <= 1)
        if short_or_dash / len(tokens) > 0.6 and len(tokens) >= 4:
            return True
    return False


def translate_interview_text(client: genai.Client, text: str) -> str:
    """將考官語音轉錄翻成精簡、好掃讀的繁體中文"""
    prompt = (
        f"你是專業的 IT 面試即時口譯，請將以下英文語音轉錄翻成精簡、自然的{TARGET_LANG}，方便快速掃讀。\n"
        "規則：\n"
        "1. 保留常見技術縮寫與型號（如 VLAN、DNS、DHCP、VPN、VMware、ESXi、RPO、RTO、SLA、FPS）；句子保持短潔，不加冗長括號註解。\n"
        "2. 若原文只是半句或殘句，忠實翻譯現有字詞，不自行腦補。\n"
        "3. 若原文是無意義雜訊或語助詞，只回覆 [SKIP]。\n"
        "4. 只輸出翻譯結果，不加前綴。\n\n"
        f"原文：{text}"
    )
    try:
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
        )
        return (response.text or "").strip()
    except Exception:
        return "[翻譯暫時受限，請參考上方原文]"


def generate_answer_script(client: genai.Client, question_block: str) -> str:
    """針對考官的問題生成「中文回答方向」與「可直接開口的英文口語逐字稿」"""
    prompt = (
        "你是一位資深 IT Infrastructure 工程師的面試即時提詞助手。以下是面試官剛才說的一段話或問題：\n"
        f"「{question_block}」\n\n"
        f"候選人背景參考：{CANDIDATE_PROFILE}\n\n"
        "請判斷這段話是否包含需要候選人回答的問題、行為面試題（如 Why should we hire you?）或技術探討：\n"
        "- 只有當整段話完全是無意義單詞或純連線測試（例如 Can you hear me?）時，才回覆 [NO_ANSWER_NEEDED]。\n"
        "- 其餘情況請務必用以下固定精簡格式輸出，讓候選人在 3 秒內掃完就能直接開口回答：\n\n"
        "【回答思路（繁中）】\n"
        "• （用 2 點極簡條列回答架構：先講核心優勢/作法，再補具體實務經驗或價值）\n\n"
        "【英文回答逐字稿（可直接照唸）】\n"
        "（寫一段自然、專業、口語化的英文回答，約 3～5 句、45～75 字，句子不要太長太拗口，方便直接唸出來）"
    )
    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
            )
            return (response.text or "").strip()
        except Exception as e:
            if ("429" in str(e) or "RESOURCE_EXHAUSTED" in str(e)) and attempt == 0:
                time.sleep(1.5)
                continue
            return f"[回答生成失敗：{e}]"
    return ""


def answer_worker(client: genai.Client) -> None:
    """背景執行緒：當考官停頓結束提問或手動觸發時，生成回答逐字稿"""
    while not stop_event.is_set():
        try:
            question_block = answer_queue.get(timeout=0.3)
            if not question_block.strip():
                continue

            emit_ui("answer_loading", "正在為最新提問生成回答逐字稿...", "[提詞] 正在生成回答逐字稿...")
            script = generate_answer_script(client, question_block)
            if not script or script == "[NO_ANSWER_NEEDED]":
                emit_ui("status", "此片段無需回答，繼續監聽中...", "")
                continue

            ts = time.strftime("%H:%M:%S")
            ui_payload = f"[{ts}] 針對：{question_block}\n{script}"
            console_payload = (
                "\n" + "#" * 60 + "\n"
                f"[{ts}] AI 面試回答逐字稿（針對：{question_block}）\n"
                + "-" * 60 + "\n"
                f"{script}\n"
                + "#" * 60 + "\n"
            )
            emit_ui("answer", ui_payload, console_payload)
        except queue.Empty:
            continue
        except Exception:
            continue


def keyboard_trigger_worker() -> None:
    """監聽終端機 Enter 鍵，隨時手動觸發生成回答逐字稿"""
    while not stop_event.is_set():
        try:
            input()
            if not stop_event.is_set():
                manual_trigger_event.set()
        except EOFError:
            break
        except Exception:
            time.sleep(0.5)


def transcribe_and_assist() -> None:
    """執行本地語音辨識、即時翻譯與自動/手動觸發回答逐字稿"""
    try:
        client = get_gemini_client()
    except RuntimeError as e:
        emit_ui("error", f"[錯誤] {e}")
        stop_event.set()
        return

    t_ans = threading.Thread(target=answer_worker, args=(client,), daemon=True)
    t_key = threading.Thread(target=keyboard_trigger_worker, daemon=True)
    t_ans.start()
    t_key.start()

    emit_ui("status", f"載入語音模型 ({MODEL_SIZE})...", f"[模型] 載入中 ({MODEL_SIZE}, {DEVICE}, {COMPUTE_TYPE})...")
    model = WhisperModel(MODEL_SIZE, device=DEVICE, compute_type=COMPUTE_TYPE)
    emit_ui("status", "就緒：等待考官語音輸入...", "[就緒] 雙區置頂面試助手已啟動（按 Ctrl+C 結束）...")

    current_turn_sentences: list[str] = []
    recent_history: list[str] = []

    while not stop_event.is_set():
        if manual_trigger_event.is_set():
            manual_trigger_event.clear()
            source_list = current_turn_sentences if current_turn_sentences else recent_history[-3:]
            if source_list:
                full_q = " ".join(source_list[-4:]).strip()
                current_turn_sentences.clear()
                push_latest_question(full_q)
            else:
                emit_ui("status", "目前尚無已辨識的考官提問內容。", "[提詞] 目前尚無已辨識的考官提問內容。")

        try:
            audio_data, is_turn_end = process_queue.get(timeout=0.25)

            if len(audio_data) > 0 and np.max(np.abs(audio_data)) >= SILENCE_THRESHOLD:
                segments, _ = model.transcribe(
                    audio_data,
                    language=None if MODEL_SIZE.endswith(".en") else SOURCE_LANG,
                    initial_prompt=DOMAIN_PROMPT,
                    condition_on_previous_text=False,
                    vad_filter=True,
                    vad_parameters=dict(
                        min_silence_duration_ms=400,
                        speech_pad_ms=120,
                    ),
                )
                raw_text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
                text = clean_stutter_and_noise(raw_text)

                if not is_likely_hallucination(text):
                    translated = translate_interview_text(client, text)
                    if translated and translated != "[SKIP]":
                        ts = time.strftime("%H:%M:%S")
                        ui_sub = f"[{ts}] EN: {text}\n中: {translated}"
                        emit_ui("subtitle", ui_sub, f"[{ts}] 考官 EN: {text}\n           考官 中: {translated}\n")
                        current_turn_sentences.append(text)
                        recent_history.append(text)
                        recent_history = recent_history[-10:]

                    time.sleep(COOLDOWN_SECONDS)

            if is_turn_end and current_turn_sentences:
                full_question = " ".join(current_turn_sentences[-4:]).strip()
                current_turn_sentences.clear()
                if len(full_question.split()) >= 3:
                    push_latest_question(full_question)

        except queue.Empty:
            continue
        except Exception as e:
            emit_ui("error", f"[{time.strftime('%H:%M:%S')}] [警告] 辨識迴圈異常：{e}")
            time.sleep(1.0)


def run_overlay_ui() -> None:
    """啟動上下雙區固定顯示的置頂視窗（不累積捲動）"""
    root = tk.Tk()
    root.title("面試即時提詞（雙區固定模式）")
    root.geometry(f"{OVERLAY_WIDTH}x{OVERLAY_HEIGHT}+60+30")
    root.attributes("-topmost", True)
    root.attributes("-alpha", OVERLAY_ALPHA)
    root.configure(bg="#0E1116")

    # 頂部工具列
    top_bar = tk.Frame(root, bg="#161B22", padx=8, pady=5)
    top_bar.pack(fill=tk.X)

    status_var = tk.StringVar(value="啟動中...")
    status_lbl = tk.Label(
        top_bar,
        textvariable=status_var,
        bg="#161B22",
        fg="#8B949E",
        font=("Microsoft JhengHei UI", 9, "bold"),
    )
    status_lbl.pack(side=tk.LEFT)

    def on_trigger_click() -> None:
        manual_trigger_event.set()

    def on_clear_click() -> None:
        top_text_var.set("等待最新考官翻譯...")
        bottom_text_var.set("等待考官提問結束或點擊「立即生成回答」...")

    btn_clear = tk.Button(
        top_bar,
        text="重置顯示",
        command=on_clear_click,
        bg="#21262D",
        fg="#E6EDF3",
        relief=tk.FLAT,
        padx=8,
        pady=2,
        font=("Microsoft JhengHei UI", 9),
    )
    btn_clear.pack(side=tk.RIGHT, padx=(6, 0))

    btn_ans = tk.Button(
        top_bar,
        text="立即生成回答",
        command=on_trigger_click,
        bg="#2563EB",
        fg="#FFFFFF",
        relief=tk.FLAT,
        padx=10,
        pady=2,
        font=("Microsoft JhengHei UI", 9, "bold"),
    )
    btn_ans.pack(side=tk.RIGHT)

    # 上方區塊：只顯示最新考官翻譯（固定覆蓋，不捲動）
    top_card = tk.Frame(root, bg="#161B22", padx=10, pady=6, highlightthickness=1, highlightbackground="#30363D")
    top_card.pack(fill=tk.X, padx=8, pady=(6, 4))

    tk.Label(
        top_card,
        text="最新考官翻譯",
        bg="#161B22",
        fg="#58A6FF",
        font=("Microsoft JhengHei UI", 9, "bold"),
        anchor="w",
    ).pack(fill=tk.X)

    top_text_var = tk.StringVar(value="等待最新考官翻譯...")
    top_msg_lbl = tk.Label(
        top_card,
        textvariable=top_text_var,
        bg="#161B22",
        fg="#F0F6FC",
        font=("Microsoft JhengHei UI", 11),
        justify=tk.LEFT,
        anchor="nw",
        wraplength=OVERLAY_WIDTH - 44,
    )
    top_msg_lbl.pack(fill=tk.X, pady=(2, 0))

    # 下方區塊：固定顯示最新 AI 回答逐字稿（新回答才覆蓋，不捲動）
    bottom_card = tk.Frame(root, bg="#131917", padx=10, pady=8, highlightthickness=1, highlightbackground="#238636")
    bottom_card.pack(fill=tk.BOTH, expand=True, padx=8, pady=(4, 8))

    tk.Label(
        bottom_card,
        text="最新 AI 回答逐字稿",
        bg="#131917",
        fg="#7EE787",
        font=("Microsoft JhengHei UI", 10, "bold"),
        anchor="w",
    ).pack(fill=tk.X)

    bottom_text_var = tk.StringVar(value="等待考官提問結束或點擊「立即生成回答」...")
    bottom_msg_lbl = tk.Label(
        bottom_card,
        textvariable=bottom_text_var,
        bg="#131917",
        fg="#E6EDF3",
        font=("Microsoft JhengHei UI", 10),
        justify=tk.LEFT,
        anchor="nw",
        wraplength=OVERLAY_WIDTH - 44,
    )
    bottom_msg_lbl.pack(fill=tk.BOTH, expand=True, pady=(4, 0))

    def poll_ui_queue() -> None:
        if stop_event.is_set():
            root.destroy()
            return
        while True:
            try:
                kind, payload = ui_queue.get_nowait()
                if kind == "status":
                    status_var.set(payload)
                elif kind == "subtitle":
                    top_text_var.set(payload.strip())
                elif kind == "answer_loading":
                    status_var.set(payload)
                    bottom_text_var.set("正在整理回答思路與英文逐字稿，請稍候...")
                elif kind == "answer":
                    status_var.set("已更新最新回答逐字稿")
                    bottom_text_var.set(payload.strip())
                elif kind == "error":
                    status_var.set("發生錯誤")
                    top_text_var.set(payload.strip())
            except queue.Empty:
                break
        root.after(120, poll_ui_queue)

    def on_close() -> None:
        stop_event.set()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.after(120, poll_ui_queue)
    root.mainloop()


def main() -> None:
    t_audio = threading.Thread(target=capture_system_audio, daemon=True)
    t_work = threading.Thread(target=transcribe_and_assist, daemon=True)

    t_audio.start()
    t_work.start()

    try:
        if OVERLAY_MODE:
            run_overlay_ui()
        else:
            while not stop_event.is_set():
                time.sleep(0.3)
    except KeyboardInterrupt:
        print("\n[結束] 正在關閉面試助手...")
    finally:
        stop_event.set()
        t_audio.join(timeout=2)
        t_work.join(timeout=2)
        print("[結束] 已安全停止。", flush=True)


if __name__ == "__main__":
    main()