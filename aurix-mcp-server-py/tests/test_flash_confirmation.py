"""Flash tests use only temporary projects and simulated board reports/processes."""

import asyncio
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from aurix_mcp_server import flash_build_state, flash_dialog, server_fastmcp
from aurix_mcp_server.tooldef import ToolContext, ToolResult
from aurix_mcp_server.tools import build_run, flash_program as flash
from aurix_mcp_server.tools.ppu_scaffold import MANIFEST, TARGETS


class FlashTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="flash test "))).resolve()
        stack.enter_context(patch.dict(os.environ, {"AURIX_SELECTED_DEVICE": ""}))
        self.makefile = self.root / "Makefile"
        self.makefile.write_text("# Device: TC4D7 | Family: TC4x", encoding="ascii")
        self.firmware = self.root / "build" / "demo.elf"
        self.firmware.parent.mkdir()
        self.firmware.write_bytes(b"test firmware")
        self.board = dict(id=2, part="TC4D7", board="KIT_A3G_TC4D7_LITE",
                          serial="S1", chipId="C1", boardHardware="Lite V1")
        self.report = dict(ok=True, devices=[self.board], flasherPath="simulated-flasher")
        self.detect = stack.enter_context(patch.object(flash, "detect_connected_devices", return_value=self.report))
        self.dialog = stack.enter_context(patch.object(flash, "_confirm", new_callable=AsyncMock, return_value=True))
        self.proc = SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(b"::Warning: overlap\n", b"")))
        self.writes = []

        async def launch(exe, *args, **kwargs):
            self.assertEqual(exe, self.report["flasherPath"])
            self.writes.append([(flag, Path(args[n+1]), Path(args[n+1]).read_bytes())
                                for n, flag in enumerate(args) if flag in ("-elf", "-hex")])
            return self.proc

        self.spawn = stack.enter_context(patch.object(asyncio, "create_subprocess_exec", side_effect=launch))

    async def flash(self, **args):
        return await flash._run({"workspace": str(self.root), **args}, ToolContext(AsyncMock()))

    def dual(self):
        manifest = self.root / MANIFEST
        manifest.parent.mkdir(exist_ok=True)
        manifest.write_text(json.dumps(TARGETS))
        images = []
        for arch in TARGETS["architectures"]:
            f = self.root / "build" / arch / f"TC4D7_{arch}.hex"
            f.parent.mkdir()
            f.write_bytes(arch.encode())
            images.append(f)
        return images

    async def test_each_call_needs_its_own_dialog_and_two_fresh_probes(self):
        self.dialog.side_effect = [True, False]
        result = await self.flash()
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertIn("::Warning: overlap", result.content[0].text)
        self.assertFalse(result.structured_content["verificationRequested"])
        message = self.dialog.await_args.args[0]
        for detail in (str(self.root), "demo.elf", "TC4D7", "ID: 2", "S1", "C1", "SHA-256", "OFF"):
            self.assertIn(detail, message)
        self.assertTrue((await self.flash()).is_error)
        self.assertEqual(self.dialog.await_count, 2)
        self.assertEqual(self.detect.call_args_list, [call(use_cache=False),
                         call("simulated-flasher", use_cache=False), call(use_cache=False)])
        self.spawn.assert_awaited_once()
        self.assertEqual(self.spawn.await_args.args[1:4], ("-id", "2", "-elf"))
        flag, snapshot, data = self.writes[0][0]
        self.assertEqual((flag, data), ("-elf", self.firmware.read_bytes()))
        self.assertNotEqual(snapshot, self.firmware)
        self.assertFalse(snapshot.exists())

    async def test_dual_hex_one_approval_one_ordered_command(self):
        files = self.dual()
        self.report["devices"].append({**self.board, "id": 0, "serial": "S0"})
        result = await self.flash(device="2")
        self.assertFalse(result.is_error, result.content[0].text)
        self.dialog.assert_awaited_once()
        self.spawn.assert_awaited_once()
        self.assertEqual(self.spawn.await_args.args[1:5], ("-id", "2", "-freq", "20000000"))
        self.assertEqual([(flag, data) for flag, _, data in self.writes[0]],
                         [("-hex", f.read_bytes()) for f in files])
        for f in files:
            self.assertIn(f.name, self.dialog.await_args.args[0])

    async def test_ambiguous_or_incompatible_board_never_prompts_or_writes(self):
        for devices, selector in [([], None), ([{**self.board, "part": "TC375"}], "2"),
                                  ([self.board, {**self.board, "id": 3}], None),
                                  ([self.board, self.board], "2"), ([self.board], "kit"),
                                  ([self.board], "1")]:
            with self.subTest(devices=devices, selector=selector):
                self.report["devices"] = devices
                self.assertTrue((await self.flash(device=selector)).is_error)
        self.detect.return_value = {"ok": False, "error": "failed"}
        self.assertTrue((await self.flash()).is_error)
        self.dialog.assert_not_awaited()
        self.spawn.assert_not_awaited()

    async def test_after_approval_replacement_unplug_and_redetection_failure_do_not_write(self):
        for fresh in [{"ok": False, "error": "DAS disconnected"}, dict(self.report, devices=[]),
                      *[dict(self.report, devices=[{**self.board, **delta}])
                        for delta in [{"serial": "S2"}, {"id": 3}, {"chipId": "C2"}]]]:
            with self.subTest(fresh=fresh):
                self.detect.side_effect = [self.report, fresh]
                self.assertTrue((await self.flash()).is_error)
        self.spawn.assert_not_awaited()

    async def test_changed_firmware_build_or_project_invalidates_consent(self):
        self.dialog.side_effect = lambda _: self.firmware.write_bytes(b"replacement") or True
        self.assertTrue((await self.flash()).is_error)

        def finish_build(_):
            with flash_build_state.guard(self.root) as directory:
                flash_build_state.record(directory, "ok")
            return True

        self.dialog.side_effect = finish_build
        self.assertTrue((await self.flash()).is_error)
        self.dialog.side_effect = lambda _: self.makefile.write_text("# Device: TC375") or True
        self.assertTrue((await self.flash()).is_error)
        self.spawn.assert_not_awaited()

    async def test_unsupported_partial_missing_and_nested_projects_do_not_write(self):
        files = self.dual()
        self.assertTrue((await self.flash(image=str(files[1]))).is_error)
        self.assertTrue((await self.flash(workspace=str(files[1].parent), image=files[1].name)).is_error)
        files[0].unlink()
        self.assertTrue((await self.flash()).is_error)
        (self.root / MANIFEST).write_text(json.dumps({**TARGETS, "architectures": ["tricore", "cdsp"]}))
        self.assertTrue((await self.flash()).is_error)
        self.dialog.assert_not_awaited()
        self.spawn.assert_not_awaited()

    async def test_single_ambiguous_elf_or_external_image_requires_valid_selection(self):
        self.firmware.with_name("older.elf").write_bytes(b"old")
        self.assertTrue((await self.flash()).is_error)
        self.assertTrue((await self.flash(image=__file__)).is_error)
        self.dialog.assert_not_awaited()
        selected = self.firmware.with_suffix(".hex")
        selected.write_bytes(b"hex")
        self.assertFalse((await self.flash(image=str(selected))).is_error)
        self.assertEqual(self.writes[0][0][0], "-hex")

    async def test_invalid_or_conflicting_project_evidence_stops_without_dialog(self):
        with patch.dict(os.environ, {"AURIX_SELECTED_DEVICE": "KIT_A2G_TC375_LITE"}):
            self.assertTrue((await self.flash()).is_error)
        with patch.dict(os.environ, {"AURIX_SELECTED_DEVICE": "unknown target"}):
            self.assertTrue((await self.flash()).is_error)
        with patch.dict(os.environ, {"AURIX_SELECTED_DEVICE": "KIT_OTHER_TC4D7_BOARD"}):
            self.assertTrue((await self.flash()).is_error)
        self.dialog.assert_not_awaited()
        self.spawn.assert_not_awaited()

    async def test_forged_approval_and_legacy_command_never_launch_anything(self):
        for args in [dict(confirmed=True), dict(command="custom"), dict(flasherPath="other.exe")]:
            self.assertTrue((await self.flash(**args)).is_error)
        self.spawn.assert_not_awaited()
        self.dialog.assert_not_awaited()

    async def test_dialog_unavailable_refusal_and_cancellation(self):
        for error in [ValueError("dialog unavailable"), ValueError("confirmation expired"), OSError("no desktop")]:
            self.dialog.side_effect = error
            self.assertTrue((await self.flash()).is_error)
        self.dialog.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.flash()
        self.spawn.assert_not_awaited()

    async def test_failed_or_interrupted_build_blocks_until_successful_root_build(self):
        async def run_build(_, __, ___, ____, _____):
            self.assertTrue((await self.flash()).is_error)
            return ToolResult.text("failed", is_error=True)
        with patch.object(build_run, "_execute", side_effect=run_build):
            result = await build_run._run({"workspace": str(self.root)}, ToolContext(AsyncMock()))
        self.assertTrue(result.is_error)
        self.assertTrue((await self.flash()).is_error)
        for result in [asyncio.CancelledError(), ToolResult.text("done", structured={"command": "make ppu"})]:
            with patch.object(build_run, "_execute", side_effect=[result]):
                try:
                    await build_run._run({"workspace": str(self.root)}, ToolContext(AsyncMock()))
                except asyncio.CancelledError:
                    pass
            self.assertTrue((await self.flash()).is_error)
        self.dialog.assert_not_awaited()
        self.spawn.assert_not_awaited()
        ok = ToolResult.text("done", structured={"command": build_run.DEFAULT_BUILD_COMMAND})
        with patch.object(build_run, "_execute", return_value=ok):
            await build_run._run({"workspace": str(self.root)}, ToolContext(AsyncMock()))
        self.assertFalse((await self.flash()).is_error)

    async def test_programmer_failure_and_timeout_are_not_retried(self):
        self.proc.communicate.return_value = (b"AURIXFlasher Exit Status: Fail\n", b"")
        self.assertTrue((await self.flash()).is_error)
        self.proc.returncode = None
        killed = asyncio.Event()
        self.proc.kill = Mock(side_effect=killed.set)

        async def until_killed():
            await killed.wait()
            return b"::Warning: partial", b""

        self.proc.communicate.side_effect = until_killed
        result = await flash._program("simulated-flasher", ["-id", "2"], .01)
        self.assertTrue(result.is_error)
        self.assertIn("partially programmed", result.content[0].text)
        self.assertIn("::Warning: partial", result.content[0].text)
        self.proc.kill.assert_called_once()
        self.assertEqual(self.spawn.await_count, 2)

    async def test_public_adapter_requires_popup_even_with_tool_autoapproval(self):
        self.dialog.return_value = False
        result = await server_fastmcp.flash_program(workspace=str(self.root))
        self.assertTrue(result.isError)
        self.dialog.assert_awaited_once()
        self.spawn.assert_not_awaited()


@unittest.skipUnless(sys.platform == "win32", "Windows native approval helper")
class WindowsConfirmationTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_yes_and_default_is_no(self):
        for button, expected in [(6, flash_dialog.APPROVED), (7, 1), (0, 2), (2, 2)]:
            box = Mock(return_value=button)
            with patch.object(flash_dialog.ctypes, "WinDLL", return_value=SimpleNamespace(MessageBoxW=box)), \
                    patch.object(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"flash?"))):
                self.assertEqual(flash_dialog.main(), expected)
            self.assertTrue(box.call_args.args[-1] & 0x100)  # second button (No) is default

    async def test_isolated_helper_only_approves_special_exit(self):
        for code in (0, 1, 2, 42):
            proc = SimpleNamespace(returncode=code, communicate=AsyncMock(return_value=(None, None)))
            with patch.object(asyncio, "create_subprocess_exec", return_value=proc) as spawn:
                if code in (0, 2):
                    with self.assertRaises(ValueError):
                        await flash._confirm("test")
                else:
                    self.assertEqual(await flash._confirm("test"), code == 42)
            self.assertEqual(spawn.await_args.args, (sys.executable, "-I", "-S", str(Path(flash_dialog.__file__).resolve())))
            proc.communicate.assert_awaited_once_with(b"test")

    async def test_dialog_timeout_and_task_cancellation_reap_helper(self):
        async def hanging(_):
            started.set()
            await asyncio.Event().wait()

        for cancel in (False, True):
            started = asyncio.Event()
            proc = SimpleNamespace(returncode=None, communicate=hanging, kill=Mock(), wait=AsyncMock())
            with patch.object(asyncio, "create_subprocess_exec", return_value=proc), \
                    patch.object(flash, "CONFIRM_SECONDS", 60 if cancel else .01):
                task = asyncio.create_task(flash._confirm("test"))
                await started.wait()
                if cancel:
                    task.cancel()
                with self.assertRaises(asyncio.CancelledError if cancel else ValueError):
                    await task
            proc.kill.assert_called_once()
            proc.wait.assert_awaited_once()
