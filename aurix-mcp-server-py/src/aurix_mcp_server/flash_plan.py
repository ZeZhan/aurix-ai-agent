"""Resolve the one project, one board and immutable image set shown for confirmation."""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .board_pins import BOARD_ALIASES, normalize_board, read_bpl
from . import flash_build_state
from .context import load_workspace_context
from .tools.ppu_scaffold import MANIFEST, TARGETS


@dataclass(frozen=True)
class Image:
    label: str
    path: Path
    digest: str


@dataclass(frozen=True)
class Plan:
    workspace: Path
    part: str
    kit: str | None
    images: tuple[Image, ...]
    build_generation: str


def _image(root: Path, label: str, path: Path) -> Image:
    path = path.resolve()
    if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"Missing, empty or non-project image: {path}. Build the project first.")
    if path.suffix.lower() not in {".elf", ".hex"}:
        raise ValueError("Expected an ELF or Intel HEX project image")
    return Image(label, path, hashlib.sha256(path.read_bytes()).hexdigest())


def prepare(workspace: Path, image: str | None) -> Plan:
    root = workspace.resolve(strict=True)
    if any((p / MANIFEST).exists() or (p / "soc-project.json").exists() for p in root.parents):
        raise ValueError("Select the multi-architecture project root; refusing a partial flash.")
    generation = flash_build_state.generation(root)
    manifest = root / MANIFEST
    ppu = manifest.is_file()
    if ppu and json.loads(manifest.read_text(encoding="utf-8")) != TARGETS:
        raise ValueError("Unsupported architecture combination; no partial flash is permitted.")
    if ((root / "soc-project.json").exists() or any((root / p).is_dir() for p in ("CDSP", "SCR"))
            or ((root / "PPU").is_dir() and not ppu)):
        raise ValueError("Unrecognized multi-architecture project; refusing a partial flash.")
    parts = {"TC4D7"} if ppu else set()
    bpl_family = ""
    kits: set[str] = set()
    loaded = load_workspace_context(str(root))
    if loaded.exists and loaded.data is None:
        raise ValueError("Invalid project context; cannot establish board identity")
    context = loaded.data or {}
    selectors = [context.get(k) for k in ("device", "board", "selectedBoard")]
    makefile = root / "Makefile"
    if makefile.is_file():
        with makefile.open(encoding="utf-8-sig", errors="replace") as f:
            match = re.search(r"^# Device: (\w+)", f.read(2048), re.MULTILINE)
        if match:
            selectors.append(match[1])
    if (root / "board_pin_label.bpl").is_file():
        pins = read_bpl(root / "board_pin_label.bpl")
        if pins["status"] != "detected":
            raise ValueError("Invalid/conflicting project board pin label file; cannot establish board identity")
        selectors.append(pins["board"])
        if pins["device"]:
            family = re.fullmatch(r"(TC[2-4][0-9A-F])X\w*", pins["device"], re.I)
            if family:
                bpl_family = family[1].upper()
            else:
                selectors.append(pins["device"])
    if not ppu and not any(selectors):
        raise ValueError("No project target evidence; select a project with an identified target.")
    selectors.append(os.environ.get("AURIX_SELECTED_DEVICE"))
    for selector in selectors:
        if not selector:
            continue
        if isinstance(selector, dict):
            selector = selector.get("name")
        if not isinstance(selector, str):
            raise ValueError("Cannot identify the selected project target")
        value = selector.strip().upper()
        if value in BOARD_ALIASES or value.startswith("KIT_"):
            kit = normalize_board(value)
            if kit:
                kits.add(kit)
                value = kit
        match = re.search(r"TC(?:[234]\d{2}|4[A-Z]\d)(?!\d)", value)
        if not match or (value not in kits and value != match[0]):
            raise ValueError(f"Unknown project/board target: {value}")
        parts.add(match[0])
    if len(parts) != 1 or len(kits) > 1 or (bpl_family and not next(iter(parts)).startswith(bpl_family)):
        raise ValueError("Unknown or conflicting project/selected board targets. Select the correct project board.")
    if ppu:
        if image:
            raise ValueError("Partial TriCore/PPU updates are not supported. Omit image to flash the complete project.")
        files = [(t, root / "build" / t / f"TC4D7_{t}.hex") for t in ("tricore", "ppu")]
    elif image:
        expanded = image.replace("${workspaceFolder}", str(root)).replace("${workspaceRoot}", str(root))
        files = [("TriCore", root / expanded)]
    else:
        candidates = sorted({*root.glob("*.elf"), *(root / "build").rglob("*.elf")})
        if len(candidates) != 1:
            raise ValueError("No unique TriCore ELF. Build first or specify the intended project image explicitly.")
        files = [("TriCore", candidates[0])]
    images = tuple(_image(root, *f) for f in files)
    if len({i.path for i in images}) != len(images):
        raise ValueError("Expected distinct project images")
    for i in images:
        for parent in i.path.parents:
            if parent == root:
                break
            if (parent / MANIFEST).exists() or (parent / "soc-project.json").exists() or (parent / "Makefile").exists():
                raise ValueError("Image belongs to a nested project; select its project root instead.")
    return Plan(root, parts.pop(), next(iter(kits), None), images, generation)


@dataclass(frozen=True)
class Board:
    id: int
    part: str
    kit: str
    serial: str
    chip_id: str
    hardware: str


def select_board(report: dict, plan: Plan, requested_id: str | None) -> Board:
    if not report.get("ok"):
        raise ValueError(f"Board detection failed: {report.get('error', 'unknown error')}")
    boards = []
    ids = [row["id"] for row in report["devices"]]
    if len(set(ids)) != len(ids):
        raise ValueError("Board detection reported duplicate flasher IDs; no unambiguous target.")
    for d in report["devices"]:
        if d["part"] == plan.part and (not plan.kit or plan.kit == d["board"]):
            boards.append(Board(d["id"], d["part"], d["board"] or "", d["serial"] or "",
                                d["chipId"], d["boardHardware"] or ""))
    if requested_id is not None:
        if not re.fullmatch(r"\d+", requested_id):
            raise ValueError("Select a numeric flasher ID from flash_list_devices")
        boards = [b for b in boards if b.id == int(requested_id)]
    if not boards:
        raise ValueError(f"No matching connected board for {plan.kit or plan.part} and the requested ID")
    if len(boards) != 1:
        choices = ", ".join(f"ID {b.id} (serial {b.serial or 'not reported'})" for b in boards)
        raise ValueError(f"Multiple matches: {choices}. Ask the user to select one ID.")
    return boards[0]


def prompt(plan: Plan, board: Board) -> str:
    files = "\n".join(f"{i.label}: {i.path.relative_to(plan.workspace)}  [SHA-256 {i.digest[:12]}]"
                      for i in plan.images)
    return (f"Erase/program ONE connected board?\n\nProject: {plan.workspace}\n"
            f"Target: {board.kit or board.hardware or board.part} ({board.part})\n"
            f"Flasher ID: {board.id}    Serial: {board.serial or 'not reported'}    Chip ID: {board.chip_id}\n"
            f"Images:\n{files}\n\n"
            f"Debug frequency: {'20 MHz' if len(plan.images) > 1 else 'flasher default'}\n"
            "Explicit read-back verification: OFF\n"
            "Yes approves only this operation. No cancels without writing.")
