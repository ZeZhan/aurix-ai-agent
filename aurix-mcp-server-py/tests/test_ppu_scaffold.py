import asyncio
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aurix_mcp_server import server_fastmcp
from aurix_mcp_server.tools import ads_create_project as acp
from aurix_mcp_server.tools import examples, ppu_build, ppu_scaffold, scan_project


class PpuScaffoldTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pack = self.root / "libstore/DeviceFeatures/pack/1"
        self.cache = self.root / "cache"
        self.ws = self.root / "project"
        for p in (patch.object(acp, "DEVICE_PROJECTS_CACHE", str(self.cache)),
                  patch.object(acp, "resolve_studio_dir", return_value=str(self.root))):
            p.start()
            self.addCleanup(p.stop)

    def pack_file(self, name, text="stub\n"):
        path = self.pack / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def install(self):
        for name in ("arc-llvm/bin/clang.exe", "arc-llvm/bin/ld.lld.exe", "arc-llvm/bin/llvm-objcopy.exe",
                     "tricore-gcc11/bin/tricore-elf-gcc.exe", "tricore-gcc11/bin/tricore-elf-objcopy.exe"):
            binary = self.root / name
            binary.parent.mkdir(parents=True, exist_ok=True)
            binary.touch()
        base = "ProjectTemplates/TC4DA/"
        for i in range(6):
            self.pack_file(base + f"TriCore/Cpu{i}_Main.c.template",
                           "<#if PPU>\nstart_ppu();\n</#if>\n<#if CDSP>\n<#list cdsp as i>\n"
                           "start_cdsp(${i});\n</#list>\n</#if>\n<#if SCR?has_content>\nstart_scr();\n</#if>\n")
        for name in ("TriCore/AllowAccess.c", "TriCore/AllowAccess.h", "Tricore_PPU/PpuInterface.c",
                     "Tricore_PPU/PpuInterface.h", "Tricore_PPU/SharedData/SharedData.h",
                     "PPU/Ppu_Main.c", "PPU/TricoreInterface.c", "PPU/TricoreInterface.h"):
            self.pack_file(base + name)
        cfg = base + "TriCore/Configurations/Commons/"
        self.pack_file(cfg + "Ifx_Cfg.h.template",
                       '<#if DaveCe>\n#error Dave\n<#elseif SimpleMain>\n<#if PPU>\n#define PPU_ON\n</#if>\n'
                       '<#else>\n#error SimpleMain\n</#if>\n<#if Device == "TC4D7Xx">\n#define TC4D7\n'
                       '<#elseif Device == "TC4D9Xx">\n#error TC4D9\n<#else>\n#error Device\n</#if>\n')
        self.pack_file(cfg + "Ifx_Cfg_Ssw.c.template", "<#if Tricore || PPU>\nclock_setup();\n</#if>\n")
        for name in ("Ifx_Cfg_Ssw.h", "Ifx_Cfg_SswBmhd.c"):
            self.pack_file(cfg + name)
        self.pack_file("Linker_conf/LLVM/TC4DA/Lcf_Llvm_ArcEV_Ppu.lsl")
        self.pack_file("Linker_conf/Gcc/TC4DA/Lcf_Gcc_Tricore_Tc.lsl")
        archive = self.pack / "iLLDs/Full_Set/Libraries.zip"
        archive.parent.mkdir(parents=True)
        with ZipFile(archive, "w") as zf:
            for name in ("Infra/Sfr/TC4Dx/IfxCpu_reg.h", "iLLD/TC4xx/ArcEV/Ppu/Std/IfxPpu.h",
                         "iLLD/TC4xx/Tricore/Ppuc/Std/IfxPpucCore.h"):
                zf.writestr(name, "stub\n")
        return archive

    def create(self, **args):
        return asyncio.run(server_fastmcp.ads_create_project(**{"device": "TC4D7", **args}))

    def test_slow_extraction_reports_progress_then_returns_a_usable_workspace(self):
        self.install()
        entered, release = threading.Event(), threading.Event()
        extract = acp.extract_zip
        messages = []

        def slow_extract(src, dest):
            entered.set()
            if not release.wait(2):
                raise TimeoutError("no MCP progress during extraction")
            return extract(src, dest)

        async def progress(count, total, message):
            messages.append(message)
            if entered.is_set() and "elapsed" in message:
                release.set()

        async def run():
            ctx = AsyncMock()
            ctx.report_progress.side_effect = progress
            result = await server_fastmcp.ads_create_project(
                device="TC4D7", workspace=str(self.ws), additionalArchitectures=["ppu"], ctx=ctx)
            self.assertFalse(result.isError, result.content)
            self.assertTrue(result.structuredContent["buildReady"])
            self.assertIn("Makefile: present", (await scan_project._run(
                {"projectPath": str(self.ws)}, None)).content[0].text)

        with patch.object(acp, "extract_zip", side_effect=slow_extract), \
                patch.object(acp, "CREATE_HEARTBEAT_SECONDS", .03, create=True):
            asyncio.run(run())
        self.assertTrue(any("Extracting" in s for s in messages), messages)
        self.assertTrue(any("Deploying" in s for s in messages), messages)

    def test_public_tool_creates_single_workspace_from_isolated_cache(self):
        self.install()
        (self.ws / ".aurix-ai").mkdir(parents=True)
        context = self.ws / ".aurix-ai/context.json"
        context.write_text("{}", encoding="utf-8")
        cached = self.create(additionalArchitectures=["ppu"])
        self.assertFalse(cached.isError, cached.content)
        self.assertIsNone(cached.structuredContent["deployedTo"])
        self.assertEqual(self.cache / "TC4D7-tricore-ppu", Path(cached.structuredContent["cachePath"]))
        with patch.object(acp, "extract_zip", side_effect=AssertionError("cache was not reused")):
            result = self.create(workspace=str(self.ws), additionalArchitectures=["ppu"])
        self.assertFalse(result.isError, result.content)
        self.assertTrue(result.structuredContent["buildReady"])
        self.assertEqual((self.ws / "Cpu0_Main.c").read_text(), "start_ppu();\n")
        self.assertEqual((self.ws / "Configurations/Ifx_Cfg.h").read_text(), "#define PPU_ON\n#define TC4D7\n")
        self.assertEqual((self.ws / "Configurations/Ifx_Cfg_Ssw.c").read_text(), "clock_setup();\n")
        self.assertEqual(context.read_text(), "{}")
        for item in ("PPU/Ppu_Main.c", "PPU/TricoreInterface.c", "PPU/TricoreInterface.h",
                     "PPU/Lcf_Llvm_ArcEV_Ppu.lsl", "Lcf/Gcc/Lcf_Gcc_Tricore_Tc.lsl", "PpuInterface.c",
                     "PpuInterface.h", "PpuShared/SharedData/SharedData.h", "Cpu5_Main.c"):
            self.assertTrue((self.ws / item).is_file(), item)
        for item in ("CDSP", "SCR", ".device_project_ready"):
            self.assertFalse((self.ws / item).exists(), item)
        self.assertEqual(json.loads((self.ws / ppu_scaffold.MANIFEST).read_text())["architectures"],
                         ["tricore", "ppu"])
        self.assertTrue(self.create(workspace=str(self.ws)).isError)
        self.assertTrue(self.create(workspace=str(self.ws), additionalArchitectures=["ppu"]).isError)
        regen = acp.regenerate_makefile_for_workspace(str(self.ws))
        self.assertIn("TriCore + PPU Makefile", examples._build_readiness_note(str(self.ws), regen))
        scan = asyncio.run(scan_project._run({"projectPath": str(self.ws)}, None))
        self.assertIn("Makefile: present", scan.content[0].text)
        mk = (self.ws / "Makefile").read_text()
        self.assertIn("all: tricore ppu", mk)
        for t in ("tricore", "ppu"):
            self.assertIn(f"build/{t}/TC4D7_{t}.elf:", mk)
            self.assertIn(f"{t}: build/{t}/TC4D7_{t}.hex", mk)
            self.assertIn(f"build/{t}/TC4D7_{t}.map", mk)

    def test_upgrading_previous_scaffold_preserves_application(self):
        self.install()
        self.assertFalse(self.create(workspace=str(self.ws), additionalArchitectures=["ppu"]).isError)
        (self.ws / "Makefile").unlink()
        app = self.ws / "PPU/Ppu_Main.c"
        app.write_text("customized", encoding="utf-8")
        result = self.create(workspace=str(self.ws), additionalArchitectures=["ppu"])
        self.assertFalse(result.isError, result.content)
        self.assertTrue((self.ws / "Makefile").is_file())
        self.assertEqual(app.read_text(), "customized")

    def test_cancel_during_extraction_does_not_deploy_or_race_a_retry(self):
        self.install()
        entered, release = threading.Event(), threading.Event()
        extract = acp.extract_zip

        def slow_extract(src, dest):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test did not release extractor")
            return extract(src, dest)

        async def run():
            args = {"device": "TC4D7", "workspace": str(self.ws), "additionalArchitectures": ["ppu"]}
            task = asyncio.create_task(server_fastmcp.ads_create_project(**args))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 5))
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                retry = await server_fastmcp.ads_create_project(**args)
                self.assertTrue(retry.isError)
                self.assertIn("Another project creation", retry.content[0].text)
            finally:
                release.set()

        with patch.object(acp, "extract_zip", side_effect=slow_extract):
            asyncio.run(run())  # waits for the current filesystem operation to drain
        self.assertFalse(self.ws.exists())
        self.assertFalse((self.cache / "TC4D7-tricore-ppu" / ".device_project_ready").exists())
        self.assertFalse(self.create(workspace=str(self.ws), additionalArchitectures=["ppu"]).isError)

    def test_device_and_architecture_filtering(self):
        common = "Libraries/iLLD/TC4xx/CpuGeneric"
        tri = "Libraries/iLLD/TC4xx/Tricore/test.c"
        ppu = "Libraries/iLLD/TC4xx/ArcEV/test.c"
        shared = f"{common}/_PinMap/TC4Dx/A_PinMap_TC4Dx_BGA292_COM.c"
        other = f"{common}/_PinMap/TC4Dx/A_PinMap_TC4Dx_BGA436_COM.c"
        wrong_device = f"{common}/_Impl/TC49xN/other.h"
        for name in (tri, ppu, shared, other, wrong_device):
            file = self.ws / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        for t, specific in (("tricore", tri), ("ppu", ppu)):
            sources, includes = ppu_build._library_inputs(self.ws, t)
            self.assertEqual(set(sources), {specific, shared})
            self.assertNotIn(str(Path(wrong_device).parent.as_posix()), includes)

    def test_default_and_empty_options_keep_existing_cache_and_makefile(self):
        archive = self.install()
        archive.rename(archive.with_name("TC4DA.zip"))
        base = self.pack / "ProjectTemplates/TC4DA/TriCore"
        self.pack_file(str((base / "Configurations/TC4D7Xx/SimpleMain/Ifx_Cfg.h").relative_to(self.pack)),
                       "#define DEVICE_TC4DX 1\n")
        for args in ({}, {"additionalArchitectures": []}):
            result = self.create(workspace=str(self.ws), **args)
            self.assertFalse(result.isError, result.content)
            self.assertEqual(Path(result.structuredContent["cachePath"]), self.cache / "TC4DA")
            self.assertTrue((self.ws / "Makefile").is_file())
            self.assertFalse((self.ws / "PPU").exists())
            self.assertNotIn("start_ppu", (self.ws / "Cpu0_Main.c").read_text())
        result = self.create(additionalArchitectures=["ppu"])
        self.assertFalse(result.isError, result.content)
        self.assertTrue((self.cache / "TC4D7-tricore-ppu/Makefile").exists())
        self.assertTrue((self.cache / "TC4DA/Makefile").is_file())

    def test_invalid_requests_do_not_write_workspace(self):
        for args in ({"additionalArchitectures": ["ppu"], "device": "TC375"},
                     {"additionalArchitectures": ["cdsp"]}, {"additionalArchitectures": ["ppu", "ppu"]}):
            result = self.create(workspace=str(self.ws), **args)
            self.assertTrue(result.isError, args)
            self.assertFalse(self.ws.exists())
        self.ws.mkdir()
        source = self.ws / "Cpu0_Main.c"
        source.write_text("user", encoding="utf-8")
        result = self.create(workspace=str(self.ws), additionalArchitectures=["ppu"])
        self.assertTrue(result.isError)
        self.assertEqual(source.read_text(), "user")
        self.assertFalse(self.cache.exists())

    def test_incomplete_pack_fails_without_deploying(self):
        archive = self.install()
        ppu_main = self.pack / "ProjectTemplates/TC4DA/PPU/Ppu_Main.c"
        ppu_main.unlink()
        result = self.create(workspace=str(self.ws), additionalArchitectures=["ppu"])
        self.assertTrue(result.isError)
        self.assertIn("Ppu_Main.c", result.content[0].text)
        self.assertFalse(self.ws.exists())
        self.assertFalse((self.cache / "TC4D7-tricore-ppu/.device_project_ready").exists())
        with ZipFile(archive, "w") as zf:
            zf.writestr("iLLD/TC37A/other.h", "")
        result = self.create(workspace=str(self.ws), additionalArchitectures=["ppu"])
        self.assertTrue(result.isError)
        self.assertIn("lacks TC4D7 + PPU", result.content[0].text)
        self.assertFalse(self.ws.exists())

    def test_split_simple_main_uses_device_configuration_and_paired_linker_scripts(self):
        self.install()
        tc = self.pack / "ProjectTemplates/TC4DA/TriCore"
        def move(src, dest):
            dest.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dest)
        move(tc / "Cpu0_Main.c.template", tc / "SimpleMain/Cpu0_Main.c.template")
        for name in ("AllowAccess.c", "AllowAccess.h"):
            move(tc / name, tc.parent / "Tricore_PPU" / name)
        cfg = tc / "Configurations"
        move(cfg / "Commons/Ifx_Cfg.h.template", cfg / "TC4D7Xx/SimpleMain/Ifx_Cfg.h.template")
        move(cfg / "Commons", cfg / "TC4D7Xx/Commons")
        (tc.parent / "PPU/TricoreInterface.h").unlink()
        (tc.parent / "PPU/TricoreInterface.c").unlink()
        move(self.pack / "Linker_conf/LLVM/TC4DA/Lcf_Llvm_ArcEV_Ppu.lsl",
             self.pack / "Linker_conf/PPU/TC4DA/ppu.lsl")
        self.pack_file("Linker_conf/Gcc/TC4DA/Tricore/Lcf_Gcc_Tricore_Tc.lsl", "wrong")
        args = {"additionalArchitectures": ["ppu"], "workspace": str(self.ws)}
        self.assertTrue(self.create(**args).isError)
        self.assertFalse(self.cache.exists())
        self.pack_file("Linker_conf/Gcc/TC4DA/PPU/Lcf_Gcc_Tricore_Tc.lsl", "PPU reserved")
        result = self.create(**args)
        self.assertFalse(result.isError, result.content)
        self.assertEqual((self.ws / "Lcf/Gcc/Lcf_Gcc_Tricore_Tc.lsl").read_text(), "PPU reserved")
        self.assertTrue((self.ws / "PPU/Lcf_Llvm_ArcEV_Ppu.lsl").is_file())
        self.assertEqual((self.ws / "Cpu0_Main.c").read_text(), "start_ppu();\n")
        self.assertFalse((self.ws / "PPU/TricoreInterface.c").exists())

    def test_unsupported_ide_or_missing_tools_leave_cached_template_and_workspace_untouched(self):
        self.install()
        staged = self.create(additionalArchitectures=["ppu"])
        self.assertFalse(staged.isError)
        marker = Path(staged.structuredContent["cachePath"]) / ".device_project_ready"
        before = marker.read_bytes()
        (self.root / "arc-llvm/bin/clang.exe").unlink()
        args = {"additionalArchitectures": ["ppu"], "workspace": str(self.ws)}
        self.assertIn("ARC LLVM", self.create(**args).content[0].text)
        (self.pack / "ProjectTemplates/TC4DA/ARC").mkdir()
        self.assertIn("Unsupported TC4D7 + PPU project layout", self.create(**args).content[0].text)
        self.assertEqual(marker.read_bytes(), before)
        self.assertFalse(self.ws.exists())
