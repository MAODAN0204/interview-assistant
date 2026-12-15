import ctypes
import ctypes.wintypes
from pathlib import Path

KEY_FILE = Path(__file__).with_name("gemini_key.bin")


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


crypt32 = ctypes.windll.crypt32
kernel32 = ctypes.windll.kernel32


def encrypt_dpapi(plain_text: str) -> bytes:
    data = plain_text.encode("utf-8")
    in_buf = ctypes.create_string_buffer(data, len(data))
    in_blob = DATA_BLOB(len(data), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = DATA_BLOB()

    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "GeminiAPIKey",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError("DPAPI 加密失敗")

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


if __name__ == "__main__":
    api_key = input("請輸入 GEMINI_API_KEY（輸入後按 Enter）: ").strip()
    if not api_key:
        raise ValueError("API Key 不可為空")
    KEY_FILE.write_bytes(encrypt_dpapi(api_key))
    print(f"已加密儲存至：{KEY_FILE}")