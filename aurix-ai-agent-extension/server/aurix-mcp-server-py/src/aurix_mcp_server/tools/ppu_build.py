"""Root GNU Make build for the TC4D7 SimpleMain TriCore + PPU layout."""

from pathlib import Path


_COMMON = ("Libraries/Infra/Platform", "Libraries/Infra/Sfr/TC4Dx",
           "Libraries/Service/CpuGeneric", "Libraries/iLLD/TC4xx/CpuGeneric")
_TARGETS = {
    "tricore": ("Libraries/Infra/Ipc", "Libraries/Infra/Ssw/TC4xx/Tricore",
                "Libraries/Service/Tricore", "Libraries/iLLD/TC4xx/Tricore"),
    "ppu": ("Libraries/iLLD/TC4xx/ArcEV",),
}


def _library_inputs(root: Path, target: str) -> tuple[list[str], list[str]]:
    includes = {".", "Configurations", "PpuShared/SharedData"}
    sources: list[str] = []
    if target == "ppu":
        includes.add("PPU")
    for dirname in (*_COMMON, *_TARGETS[target]):
        base = root / dirname
        for path in base.rglob("*"):
            rel = path.relative_to(root)
            if any(part in {"_Impl", "_PinMap"} and rel.parts[i + 1].startswith("TC4")
                   and rel.parts[i + 1] != "TC4Dx" for i, part in enumerate(rel.parts[:-1])):
                continue
            if path.suffix not in {".h", ".c"}:
                continue
            # iLLD uses both basename includes and paths relative to parent directories.
            includes.update(parent.as_posix() for parent in rel.parents)
            if path.suffix == ".c":
                if "_PinMap" in rel.parts and "_PinMap_TC4Dx_" in path.name and not path.name.endswith("_BGA292_COM.c"):
                    continue
                sources.append(rel.as_posix())
    return sorted(sources), sorted(includes)


def generate(root: Path, gcc_prefix: str, arc_bin: str) -> None:
    parts = [
        "# Generated TC4D7 TriCore + PPU build. Run make all, make tricore, make ppu or make clean.",
        ".DEFAULT_GOAL := all", ".DELETE_ON_ERROR:", ".PHONY: all tricore ppu clean",
        "all: tricore ppu", f"TC_PREFIX ?= {gcc_prefix or 'tricore-elf-'}",
        f"ARC_BIN ?= {arc_bin}", 'tricore_CC = "$(TC_PREFIX)gcc"', 'tricore_COPY = "$(TC_PREFIX)objcopy"',
        'ppu_CC = "$(ARC_BIN)/clang"', 'ppu_COPY = "$(ARC_BIN)/llvm-objcopy"',
        "tricore_FLAGS := -mtc18 -std=gnu99 -Og -g -ffunction-sections -fdata-sections -fstrict-volatile-bitfields",
        "ppu_FLAGS := -mcpu=tc4d -march=av2hs -DIFX_ILLD_PPU_USAGE -O2 -g -gdwarf-2 -fshort-enums",
        "tricore_LD := -mtc18 -nocrt0 -Wl,--gc-sections,--no-warn-rwx-segments",
        "ppu_LD := -mcpu=tc4d -march=av2hs -lcrt0 -lnsim -Wl,--gc-sections,-Csections,-Csize,-Cunmangle",
        "tricore_SCRIPT := Lcf/Gcc/Lcf_Gcc_Tricore_Tc.lsl", "ppu_SCRIPT := PPU/Lcf_Llvm_ArcEV_Ppu.lsl",
    ]
    for target in _TARGETS:
        sources, includes = _library_inputs(root, target)
        out = f"build/{target}"
        stem = f"{out}/TC4D7_{target}"
        user = "*.c Configurations/*.c" if target == "tricore" else "PPU/*.c"
        parts.extend([
            f"{target}_SRCS := $(wildcard {user}) " + " \\\n  ".join(sources),
            f"{target}_OBJS := $(patsubst %.c,{out}/%.o,$({target}_SRCS))",
            f"{target}_DIRS := $(sort $(patsubst %/,%,$(dir $({target}_OBJS))))",
            f"$({target}_DIRS):", '\t@mkdir -p "$@"',
            f"{out}/includes.rsp: Makefile | $({target}_DIRS)",
            "\t$(file >$@," + " ".join("-I" + i for i in includes) + ")",
            f"{out}/%.o: %.c {out}/includes.rsp Makefile | $({target}_DIRS)",
            f'\t$({target}_CC) $({target}_FLAGS) -DIFX_PIN_PACKAGE_BGA292_COM @{out}/includes.rsp -MMD -MP -c "$<" -o "$@"',
            f"{target}: {stem}.hex",
            # The map is a linker side effect: restore it even if only that file was deleted.
            f"ifeq ($(wildcard {stem}.map),)", f".PHONY: {target}-missing-map",
            f"{stem}.elf: {target}-missing-map", "endif",
            f"{stem}.elf: $({target}_OBJS) $({target}_SCRIPT) Makefile",
            f"\t$(file >{out}/objects.rsp,$({target}_OBJS))",
            f'\t$({target}_CC) $({target}_LD) -T"$({target}_SCRIPT)" '
            + (f"-Wl,-Map,{stem}.map" if target == "tricore" else f"-Wl,-Coutput={stem}.map")
            + f' @{out}/objects.rsp -o "$@"',
            f"{stem}.hex: {stem}.elf", f'\t$({target}_COPY) -O ihex "$<" "$@"',
            f"-include $({target}_OBJS:.o=.d)",
        ])
    parts.extend(["clean:", "\trm -rf build/tricore build/ppu", ""])
    (root / "Makefile").write_text("\n".join(parts), encoding="utf-8")
