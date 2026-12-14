"""Program one confirmed board using one AURIXFlasher invocation."""

from __future__ import annotations

import asyncio
import glob
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

from .. import flash_build_state, flash_dialog, flash_plan
from ..connected_devices import detect_connected_devices
from ..context import context_get
from ..tooldef import ToolContext, ToolResult

DEFAULT_TIMEOUT_MS = 180_000
CONFIRM_SECONDS = 120
_flash_lock = asyncio.Lock()


def _configured_studio_roots(context_data: Optional[dict[str, Any]]) -> list[str]:
    configured = (context_get(context_data, "toolchain", "adsStudioPath")
                  or os.environ.get("AURIX_ADS_STUDIO_PATH") or os.environ.get("AURIX_IDE_PATH"))
    if not isinstance(configured, str) or not configured.strip():
        return []
    path = os.path.abspath(configured.strip())
    return [os.path.dirname(path) if os.path.isfile(path) else path]


def _probe_known_flasher_locations(file_names: list[str], preferred_roots: Optional[list[str]] = None) -> Optional[str]:
    if sys.platform != "win32":
        return None
    layouts = [
        "tools/AurixFlasherSoftwareTool_*", "eclipse/plugins/com.ifx.ads2.flash_*/AurixFlasherSoftwareTool_*",
        "plugins/com.ifx.ads2.flash_*/AurixFlasherSoftwareTool_*",
        "eclipse/plugins/com.ifx.ads2.flash_*/AurixFlasherSoftwareTool/*",
        "plugins/com.ifx.ads2.flash_*/AurixFlasherSoftwareTool/*",
        "plugins/com.rt.hightec.tcf.agent.launcher_*", "eclipse/plugins/com.rt.hightec.tcf.agent.launcher_*",
        "tools/*", "tools",
    ]
    for root in [*(preferred_roots or []), r"C:\Infineon\*"]:
        for layout in layouts:
            for directory in glob.glob(os.path.join(root, os.path.normpath(layout))):
                for sub in ("", "bin", "res"):
                    for name in file_names:
                        candidate = os.path.join(directory, sub, name)
                        if os.path.isfile(candidate):
                            return os.path.abspath(candidate)
    return None


async def _confirm(message: str) -> bool:
    if sys.platform != "win32":
        raise ValueError("An interactive local Windows confirmation is required; nothing was flashed.")
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-S", str(Path(flash_dialog.__file__).resolve()),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        await asyncio.wait_for(proc.communicate(message.encode("utf-8")), CONFIRM_SECONDS)
    except asyncio.TimeoutError:
        raise ValueError("Flash confirmation expired; nothing was flashed.") from None
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode == flash_dialog.APPROVED:
        return True
    if proc.returncode == 1:
        return False
    raise ValueError("Flash confirmation dialog unavailable; nothing was flashed.")


async def _program(exe: str, arguments: list[str], timeout: float) -> ToolResult:
    proc = await asyncio.create_subprocess_exec(
        exe, *arguments, cwd=os.path.dirname(exe), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    task = asyncio.create_task(proc.communicate())
    expired = False
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout)
    except asyncio.TimeoutError:
        expired = True
    finally:
        if proc.returncode is None:
            proc.kill()
        stdout, stderr = await task
    out, err = (stream.decode("utf-8", errors="replace") for stream in (stdout, stderr))
    warnings = [line for line in (out + "\n" + err).splitlines() if "warning" in line.lower()]
    ok = (not expired and proc.returncode == 0
          and not re.search(r"Exit Status:\s*Fail", out + "\n" + err, re.I))
    text = ("Programming succeeded; read-back verification was not requested. Runtime not verified."
            if ok else f"Programming failed (exit {proc.returncode}); board state uncertain. No automatic retry.")
    if expired:
        text = "Flash timed out after starting; board may be partially programmed. No automatic retry."
    if not ok:
        text += "\n" + (err or out)[-2000:]
    return ToolResult.text("\n".join([text, *warnings]), is_error=not ok,
                           structured={"ok": ok, "exitCode": proc.returncode, "warnings": warnings,
                                       "verificationRequested": False, "stdout": out, "stderr": err})


async def _run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    if _flash_lock.locked():
        return ToolResult.text("Another flash confirmation or programming operation is active.", is_error=True)
    async with _flash_lock:
        try:
            if set(args) - {"workspace", "image", "device", "timeoutMs"}:
                raise ValueError("Unsupported flash arguments; no custom command or approval overrides.")
            root = Path(args.get("workspace") or os.getcwd()).resolve()
            image = args.get("image")
            requested_id = args.get("device")
            timeout = max(5, int(args.get("timeoutMs", DEFAULT_TIMEOUT_MS)) / 1000)
            plan = flash_plan.prepare(root, image)
            # Use the same binary for fresh detection, re-detection and writing.
            report = await asyncio.to_thread(detect_connected_devices, use_cache=False)
            board = flash_plan.select_board(report, plan, requested_id)
            exe = report["flasherPath"]
            await ctx.send_progress("Waiting for local Windows confirmation. Check the board and images in the dialog.", "stdout")
            if not await _confirm(flash_plan.prompt(plan, board)):
                return ToolResult.text("Flash cancelled by the user; nothing was flashed.", is_error=True)
            with tempfile.TemporaryDirectory(prefix="aurix-confirmed-") as directory:
                arguments = ["-id", str(board.id)]
                if len(plan.images) > 1:
                    arguments.extend(("-freq", "20000000"))
                for i, original in enumerate(plan.images):
                    copy = Path(directory) / f"{i}-{original.path.name}"
                    shutil.copyfile(original.path, copy)
                    if hashlib.sha256(copy.read_bytes()).hexdigest() != original.digest:
                        raise ValueError("Firmware changed after confirmation; nothing was flashed.")
                    arguments.extend(("-hex" if copy.suffix.lower() == ".hex" else "-elf", str(copy)))
                with flash_build_state.guard(root):
                    if flash_plan.prepare(root, image) != plan:
                        raise ValueError("Project, build or firmware changed after confirmation; nothing was flashed.")
                    fresh = await asyncio.to_thread(detect_connected_devices, exe, use_cache=False)
                    if flash_plan.select_board(fresh, plan, requested_id) != board or fresh["flasherPath"] != exe:
                        raise ValueError("Board identity changed after confirmation; nothing was flashed.")
                    result = await _program(exe, arguments, timeout)
                if result.structured_content is not None:
                    result.structured_content.update(
                        deviceId=board.id, serial=board.serial or None, workspaceRoot=str(root),
                        images=[{"path": str(i.path), "sha256": i.digest} for i in plan.images],
                    )
                return result
        except (OSError, ValueError, RuntimeError) as error:
            return ToolResult.text(f"flash_program: {error}", is_error=True)
