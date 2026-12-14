/**
 * copilotConfigGenerator.ts — On-demand generator for Copilot configuration files.
 *
 * Generates `.github/copilot-instructions.md` and `.github/skills/` files
 * based on user selections in the configurator panel. Replaces the old
 * auto-inject-on-activation approach with explicit user control.
 */
import * as fs from "fs";
import * as path from "path";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface GeneratorConfig {
  device: string;
  idePath: string;
  skills: string[];
}

export interface GenerateResult {
  filesWritten: string[];
  errors: string[];
}

// ---------------------------------------------------------------------------
// Skill definitions
// ---------------------------------------------------------------------------

export interface SkillDefinition {
  id: string;
  label: string;
  description: string;
}

export const AVAILABLE_SKILLS: SkillDefinition[] = [
  {
    id: "aurix-behaviour-workflow",
    label: "Behaviour Workflow",
    description: "Step-by-step guide for implementing hardware behaviour (blink LED, PWM, UART, etc.)",
  },
  {
    id: "aurix-code-migration",
    label: "Code Migration",
    description: "Step-by-step guide for porting code between AURIX device families",
  },
  {
    id: "aurix-illd-lookup",
    label: "iLLD Lookup",
    description: "Find exact iLLD APIs, pin symbols and registers in the project's Libraries",
  },
  {
    id: "port-mcu-demo-to-aurix",
    label: "Port MCU Demo to AURIX",
    description: "Assess a demo from another MCU platform and reimplement its behaviour on AURIX",
  },
];

// ---------------------------------------------------------------------------
// Instructions builder
// ---------------------------------------------------------------------------

function buildCopilotInstructions(config: GeneratorConfig): string {
  const lines: string[] = [
    "<!-- aurix-ai-agent:begin -->",
    "# AURIX development assistant",
    "",
    "Infineon AURIX (TriCore) workspace. The AURIX MCP server is auto-registered by",
    "the *AURIX AI Agent* extension. Prefer the MCP tools below over shell commands",
    "for anything involving AURIX hardware, building, flashing, or iLLD APIs.",
    "",
  ];

  // Device context
  if (config.device) {
    lines.push(`**Target device:** ${config.device}`, "");
  }

  lines.push(
    "## Selecting a board for flashing",
    "",
    "When the user requests flashing, call `flash_list_devices` before `flash_program`.",
    "Match the current project's target board (or exact MCU part if only a device is configured).",
    "- One match: pass its numeric `id` as a string in `flash_program.device` (e.g. `\"0\"`).",
    "- Multiple matches: list each matching ID and serial number (or `not reported`); wait for",
    "  the user to choose, then pass that ID as a string. Never pick the first board by default.",
    "- No match, unknown project target, or detection failed: explain why and do not flash.",
    "Never substitute a board name for the detected ID or call `flash_program` without it.",
    "Every write requires a fresh local Windows confirmation for that board and image set.",
    "For a generated TC4D7 TriCore + PPU project, omit `image`: both HEX files go in one operation.",
    "On cancellation, mismatch or failure, stop. Never retry automatically or use a shell, build",
    "command or debugger to bypass the flash confirmation.",
    "",
  );

  lines.push(
    "## MCP tools (resolve the names exposed by the client)",
    "",
    "- `ads_create_project` — create a build-ready device skeleton (Makefile, linker,",
    "  `Ifx_Cfg.h`, `CpuN_Main.c` stubs). Pass `workspace` to deploy directly into",
    "  the project folder. **Use first for any new/empty workspace.**",
    "- `build_run` — build the project (auto-PATHs `tricore-gcc` + `make`).",
    "- `flash_program` — flash `.elf`/`.hex` (auto-locates `aurixflasher.exe`).",
    "- `flash_list_devices` — list connected kits with board hardware version (read-only).",
    "- `examples_search` / `examples_read_source` — find and read official iLLD examples.",
    "- `examples_import` — copy an example's sources only (NOT build-ready; use for",
    "  reference files inside an existing project).",
    "- `documentation_search` — search bundled TC2xx/TC3xx/TC4Dx manuals with",
    "  device-aware routing and physical PDF page citations; continue truncated",
    "  chunks with `documentation_read`.",
    "- `illd_provision` — install/refresh iLLD libraries into a project.",
    "- `project_scan` — inspect workspace sources/includes/.cproject.",
    "",
  );

  lines.push(
    "## Requested runtime verification and debugging",
    "",
    "- When the user requests runtime verification, debugger readback, or fault",
    "  diagnosis, read and follow `aurix-debug-workflow`",
    "  before choosing debug tool arguments. This also applies after a behaviour",
    "  implementation or migration; build/flash success does not complete verification.",
    "- AURIX Debug MCP and that skill are separate and optional; both come from the",
    "  AURIX TCF Debugger extension. If either is missing, report runtime",
    "  verification as unavailable instead of improvising a debug workflow.",
    "  Discover the needed tools using their actual exposed names. If available,",
    "  use its shared VS Code session; do not create a separate debug backend.",
    "  Tool availability alone is not authorization: build-only or flash-only",
    "  requests must not automatically start runtime verification.",
    "- For an authorized \"flash, then verify with the debugger\" workflow, keep the",
    "  separate `flash_program` step and allow Debug MCP to flash again when starting",
    "  a new session. Debug MCP 0.1.31+ requires flashing and Agent `-f`; do not",
    "  send a `flash` parameter (both true and false are rejected). Prior programming",
    "  does not skip this step. If reprogramming is forbidden, do not start a new MCP",
    "  session; follow the Debug Skill's preservation and authorization rules.",
    "- Tool discovery: a tool search returns only about five tools, so search with",
    "  the exact names of the few tools needed next (for example",
    "  `ads_create_project examples_import`), not one long list. A server's tools",
    "  are available together: if any tool of a server was returned or called",
    "  successfully, its other tools exist too; search for them by exact name.",
    "  Report tools as unavailable, with the resulting verification gaps, only when",
    "  an exact-name search returns none of that server's tools. Do not loop on",
    "  searches, delegate the same tool search to subagents, invent tool names or",
    "  bypass MCP.",
    "",
    "## Task visibility",
    "",
    "For multi-step coding work, create a visible checklist with the available",
    "task-list/Todo tool before the first MCP call, then update item status while",
    "working. Include runtime verification when requested, with separate assertions",
    "and observed results. Do not add a flash step when the user explicitly says not",
    "to flash.",
    "",
    "## Hard rules",
    "",
    "1. **New/empty workspace — two paths:**",
    "   - **Writing code from scratch** → `ads_create_project` first (deploys",
    "     iLLD + linker + Makefile), then write application code.",
    "   - **Importing a complete example** → `examples_import` first, then",
    "     `ads_create_project` with `workspace` (generates only the Makefile;",
    "     it auto-skips iLLD/linker that the example already provides).",
    "2. **Before `build_run`, confirm a `Makefile` exists.** If unsure, run",
    "   `project_scan`. Don't blindly scan for purely factual questions.",
    "3. Never shell out to `make`, `tricore-gcc`, or `aurixflasher.exe`. Never",
    "   recursively search `C:\\Infineon` for toolchain binaries. For normal builds,",
    "   call `build_run` with `workspace` only (omit `command`). If an MCP build/flash",
    "   call fails, report or correct that call; do not fall back to terminal tools.",
    "4. After a generated skeleton, only write application files (`Cpu0_Main.c`,",
    "   user `.c`/`.h`). Do **not** touch `Makefile`, linker scripts, `Libraries/`,",
    "   or `Configurations/` unless the user explicitly asks to change build",
    "   configuration (extra source dirs, custom linker section, stack size, etc.).",
    "5. **Example reuse — tiered strategy:**",
    "   - If an example provides a **complete subsystem** the user needs (TFT",
    "     driver, UART shell, SPI init …), **import and adapt** it via",
    "     `examples_import` — do NOT rewrite working drivers from scratch.",
    "   - If an example is **narrower** than the user's scope (e.g. 1-LED vs.",
    "     4-LED), extract API patterns and design a proper multi-resource",
    "     implementation; do not duplicate a single-channel example N times.",
    "   - Otherwise, use the example only as an API reference.",
    "6. **Device must be known before scaffolding.** If the user's request requires",
    "   `ads_create_project` but does not specify a device, ask which AURIX",
    "   device/board to target before proceeding. Do not guess — the wrong device",
    "   wastes the entire skeleton.",
    "",
    "<!-- aurix-ai-agent:end -->",
    "",
  );

  return lines.join("\n");
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/**
 * Generate copilot-instructions.md and selected skill files into the workspace.
 * Called explicitly from the configurator UI.
 */
export function generateCopilotConfig(
  workspaceFsPath: string,
  config: GeneratorConfig,
): GenerateResult {
  const result: GenerateResult = { filesWritten: [], errors: [] };

  // --- Write copilot-instructions.md ---
  try {
    const instructionsDir = path.join(workspaceFsPath, ".github");
    fs.mkdirSync(instructionsDir, { recursive: true });
    const instructionsPath = path.join(instructionsDir, "copilot-instructions.md");
    const content = buildCopilotInstructions(config);
    fs.writeFileSync(instructionsPath, content, "utf8");
    result.filesWritten.push(".github/copilot-instructions.md");
  } catch (err) {
    result.errors.push(`copilot-instructions.md: ${String(err)}`);
  }

  // --- Write selected skill files ---
  const skillsDir = path.join(workspaceFsPath, ".github", "skills");
  for (const skillId of config.skills) {
    const skill = AVAILABLE_SKILLS.find((s) => s.id === skillId);
    if (!skill) { continue; }
    try {
      const skillDir = path.join(skillsDir, skill.id);
      fs.mkdirSync(skillDir, { recursive: true });
      const skillPath = path.join(skillDir, "SKILL.md");
      const templatePath = path.join(__dirname, "..", "skills", skill.id, "SKILL.md");
      fs.copyFileSync(templatePath, skillPath);
      result.filesWritten.push(`.github/skills/${skill.id}/SKILL.md`);
    } catch (err) {
      result.errors.push(`skill ${skill.id}: ${String(err)}`);
    }
  }

  // --- Remove skill files that were deselected ---
  for (const skill of AVAILABLE_SKILLS) {
    if (config.skills.includes(skill.id)) { continue; }
    const skillPath = path.join(skillsDir, skill.id, "SKILL.md");
    if (fs.existsSync(skillPath)) {
      try {
        fs.unlinkSync(skillPath);
        // Remove empty directory
        const dir = path.dirname(skillPath);
        if (fs.existsSync(dir) && fs.readdirSync(dir).length === 0) {
          fs.rmdirSync(dir);
        }
      } catch {
        // ignore cleanup errors
      }
    }
  }

  // Retire the old discovery entry without losing workspace-specific edits.
  const legacySkill = path.join(skillsDir, "aurix-cross-vendor-migration", "SKILL.md");
  if (result.errors.length === 0 && fs.existsSync(legacySkill)) {
    try {
      fs.copyFileSync(legacySkill, `${legacySkill}.bak`, fs.constants.COPYFILE_EXCL);
      fs.unlinkSync(legacySkill);
    } catch (err) {
      result.errors.push(`Could not retire ${legacySkill}; review the old skill and its backup: ${String(err)}`);
    }
  }

  return result;
}
