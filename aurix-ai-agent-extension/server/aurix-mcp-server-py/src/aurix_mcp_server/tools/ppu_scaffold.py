"""TC4D7 + PPU scaffolding from the installed ACS SimpleMain templates."""

import json
import re
import shutil
from pathlib import Path
from zipfile import ZipFile


MANIFEST = Path(".aurix-ai", "project-targets.json")
TARGETS = {"device": "TC4D7", "architectures": ["tricore", "ppu"]}
_LIBRARY_FILES = {
    "Infra/Sfr/TC4Dx/IfxCpu_reg.h",
    "iLLD/TC4xx/ArcEV/Ppu/Std/IfxPpu.h",
    "iLLD/TC4xx/Tricore/Ppuc/Std/IfxPpucCore.h",
}


def check_library(archive: Path) -> None:
    with ZipFile(archive) as zf:
        missing = sorted(_LIBRARY_FILES.difference(zf.namelist()))
    if missing:
        raise ValueError(f"{archive} lacks TC4D7 + PPU iLLD files: {', '.join(missing)}")


def matches(workspace: Path) -> bool:
    manifest = workspace / MANIFEST
    return manifest.is_file() and json.loads(manifest.read_text(encoding="utf-8")) == TARGETS


def _condition(expr: str) -> bool:
    values = {"PPU": True, "Tricore": True, "SimpleMain": True, "CDSP": False,
              "SCR?has_content": False, "DaveCe": False}
    if expr in values:
        return values[expr]
    if " || " in expr:
        return any(_condition(part) for part in expr.split(" || "))
    device = re.fullmatch(r'Device\s*==\s*"([^"]+)"', expr)
    if device:
        return device[1] == "TC4D7Xx"
    raise ValueError(f"Unsupported ACS PPU template condition: {expr}")


def _render(path: Path) -> str:
    """Render the pack's line-oriented FreeMarker conditionals; reject unknown live directives."""
    output: list[str] = []
    branches: list[tuple[bool, bool]] = []  # enclosing branch active, previous alternative matched
    active = True
    for line in path.read_text(encoding="utf-8-sig").splitlines(keepends=True):
        tag = line.strip()
        if tag.startswith("<#if ") and tag.endswith(">"):
            matched = active and _condition(tag[5:-1].strip())
            branches.append((active, matched))
            active = matched
        elif tag.startswith("<#elseif ") or tag == "<#else>":
            if not branches:
                raise ValueError(f"Unexpected {tag} in {path}")
            parent, taken = branches[-1]
            active = parent and not taken and (tag == "<#else>" or _condition(tag[9:-1].strip()))
            branches[-1] = parent, taken or active
        elif tag == "</#if>":
            if not branches:
                raise ValueError(f"Unexpected {tag} in {path}")
            active, _ = branches.pop()
        elif active:
            if any(token in line for token in ("<#", "</#", "${", "<%")):
                raise ValueError(f"Unsupported ACS PPU template directive in {path}: {tag}")
            output.append(line)
    if branches:
        raise ValueError(f"Unclosed ACS template condition in {path}")
    return "".join(output)


def uses_split_simple_main(tc: Path) -> bool:
    return (tc / "SimpleMain/Cpu0_Main.c.template").is_file() and not (tc / "Cpu0_Main.c.template").is_file()


def template_files(pack: Path, cores: int) -> dict[str, Path]:
    templates = pack / "ProjectTemplates" / "TC4DA"
    tc = templates / "TriCore"
    interface = templates / "Tricore_PPU"
    if not interface.is_dir():
        raise ValueError(f"Unsupported TC4D7 + PPU layout in {pack}: this generator requires "
                         "ACS SimpleMain and ARC LLVM, not ADS ARC/GNU or MetaWare templates.")
    split = uses_split_simple_main(tc)
    configs = tc / "Configurations"
    config = configs / "TC4D7Xx/Commons" if split else configs / "Commons"
    cfg_header = config.parent / "SimpleMain" if split else config
    access = interface if split else tc
    files = {
        **{f"Cpu{i}_Main.c": tc / f"Cpu{i}_Main.c.template" for i in range(cores)},
        **{name: access / name for name in ("AllowAccess.c", "AllowAccess.h")},
        **{name: interface / name for name in ("PpuInterface.c", "PpuInterface.h")},
        "PpuShared/SharedData/SharedData.h": interface / "SharedData" / "SharedData.h",
        "PPU/Ppu_Main.c": templates / "PPU/Ppu_Main.c",
        "Configurations/Ifx_Cfg.h": cfg_header / "Ifx_Cfg.h.template",
        **{f"Configurations/{name.removesuffix('.template')}": config / name
           for name in ("Ifx_Cfg_Ssw.c.template", "Ifx_Cfg_Ssw.h", "Ifx_Cfg_SswBmhd.c")},
    }
    if split:
        files["Cpu0_Main.c"] = tc / "SimpleMain/Cpu0_Main.c.template"
        files["PPU/Lcf_Llvm_ArcEV_Ppu.lsl"] = pack / "Linker_conf/PPU/TC4DA/ppu.lsl"
    else:
        files["PPU/Lcf_Llvm_ArcEV_Ppu.lsl"] = pack / "Linker_conf/LLVM/TC4DA/Lcf_Llvm_ArcEV_Ppu.lsl"
        for name in ("TricoreInterface.c", "TricoreInterface.h"):
            files[f"PPU/{name}"] = templates / "PPU" / name
    for src in files.values():
        if not src.is_file():
            raise FileNotFoundError(f"Incomplete or unsupported ACS TC4D7 + PPU template layout: {src}")
    return files


def populate(files: dict[str, Path], dest: Path) -> None:
    for relative, src in files.items():
        out = dest / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix == ".template":
            out.write_text(_render(src), encoding="utf-8")
        else:
            shutil.copy2(src, out)
    manifest = dest / MANIFEST
    manifest.parent.mkdir(exist_ok=True)
    manifest.write_text(json.dumps(TARGETS, indent=2) + "\n",
                        encoding="utf-8")


def check_workspace(workspace: Path) -> None:
    # Editor/agent setup may already exist; do not merge two firmware projects.
    if not workspace.exists():
        return
    if not workspace.is_dir():
        raise ValueError(f"Workspace is not a directory: {workspace}")
    for path in workspace.iterdir():
        if (path.name.lower() in {"libraries", "configurations", "ppu", "cdsp", "ppushared", "lcf", "build",
                                  "makefile", ".project", ".cproject"}
                or path.suffix.lower() in {".c", ".h", ".lsl", ".ld"}
                or (path == workspace / MANIFEST.parent and not path.is_dir())):
            raise ValueError(f"TC4D7 + PPU requires a new project directory; refusing to overwrite {path}")
    if (workspace / MANIFEST).exists():
        raise ValueError(f"Project target manifest already exists in {workspace}; use a new directory")


def deploy(cache: Path, workspace: Path) -> None:
    check_workspace(workspace)
    if workspace.resolve().is_relative_to(cache.resolve()):
        raise ValueError("The destination workspace must be outside the template cache")
    workspace.mkdir(parents=True, exist_ok=True)
    for path in cache.iterdir():
        if path.name.startswith("."):
            continue
        if path.is_dir():
            shutil.copytree(path, workspace / path.name)
        else:
            shutil.copy2(path, workspace / path.name)
    (workspace / MANIFEST.parent).mkdir(exist_ok=True)
    shutil.copy2(cache / MANIFEST, workspace / MANIFEST)
