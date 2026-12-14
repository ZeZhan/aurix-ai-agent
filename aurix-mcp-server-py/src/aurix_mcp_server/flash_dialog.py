"""Local user interaction only. No flasher code or tool arguments in this process."""

import ctypes
import sys
from ctypes import wintypes

# Do not use exit status 0 for consent. A helper that just exits has not approved anything.
APPROVED = 42


def main() -> int:
    if sys.platform != "win32":
        return 2
    message = sys.stdin.buffer.read().decode("utf-8")
    if not message or "\x00" in message:
        return 2
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    box = user32.MessageBoxW
    box.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    box.restype = ctypes.c_int
    # Yes/No, warning icon, default No, foreground, topmost. IDYES is the only approval.
    result = box(None, message, "AURIX AI Agent - Confirm flash", 0x4 | 0x30 | 0x100 | 0x10000 | 0x40000)
    return APPROVED if result == 6 else (1 if result == 7 else 2)


if __name__ == "__main__":
    sys.exit(main())
