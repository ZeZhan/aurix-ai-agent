---
name: port-mcu-demo-to-aurix
description: Assess a demo from another MCU platform and reimplement its observable behaviour on AURIX. Use when the user provides an MCU demo and asks to evaluate its feasibility or port it to an Infineon AURIX device.
---

# Porting an MCU Demo to AURIX

**This is functional re-implementation, not source translation.** Startup flow,
interrupt model, peripheral ownership, cache coherency and hardware wiring rarely
transfer mechanically. Never present this as "any code, one-click port." Default
to re-implementing the *behaviour* against iLLD; the report must state which parts
are concept mappings and which code comes from official Infineon examples.

## Hard rule — step 0: show the notice in chat, then wait

In a new task, after loading this skill and before any other tool call, reply
in chat with only the notice below and end your turn. Copy all four paragraphs
character for character as a blockquote, starting with the line
`**AI-assisted demo porting to AURIX**`. Do not summarise, shorten, translate or
merge it with other text. After the notice, add only this line:
`Reply **continue** to start the port, or **stop** to cancel.`
Make no tool call in this reply. Reading the notice or acknowledging it in your
reasoning, a progress update or the final report does not count as showing it.

When the user replies to continue, start step 1 and carry out their original
request. If they stop, do nothing further. Show the notice once per task; on
resume, skip step 0.

> **AI-assisted demo porting to AURIX**
>
> This independently maintained community workflow is not an official Infineon
> product. It helps you assess an MCU demo and reproduce selected behaviour on
> AURIX. You can revise, approve, or stop the proposed port before
> implementation begins.
>
> Depending on how your AI agent, model, and tools are configured, portions
> of your project may be sent to an external service for processing. Before
> using confidential or restricted material, confirm that it may be processed
> under your current configuration.
>
> Third-party components remain subject to their own licenses. Approval of a
> migration plan does not grant permission to copy, adapt, or redistribute
> material beyond what its terms allow.
>
> This workflow is provided as is. Generated code and technical findings may
> be incorrect or incomplete. A successful build or flash does not establish
> that the target behaves like the source. Review the code and report, and
> verify the required behaviour on the intended hardware before relying on
> the result.

## Separation of concerns

- **This skill** owns: behaviour extraction, device selection, feasibility grading,
  resource-ownership analysis, phase orchestration, user approvals, exception
  decisions (repair / fall back / stop), the evidence ledger, and report generation.
- **Existing MCP tools** do the real work — do not re-implement them:
  `examples_*` (find/read examples), `illd_*` (provision/lookup), `ads_*`
  (scaffold), `build_*` (compile), `flash_*` (program).
- **AURIX Debug MCP** is optional and separate. For requested runtime validation,
  use `aurix-debug-workflow` from the AURIX TCF Debugger extension for VS Code and discover the
  actual exposed `debug_*` tools. That skill owns session control, startup
  parameters and readback; this skill owns the migration assertions and ledger.

## Principle: behaviour first

Before any API mapping, write down **what the demo must be observed to do** —
inputs, outputs, timing, and exception behaviour. Map APIs only after that.
Skipping this yields code that compiles but is not behaviourally equivalent.

## Workflow

**Complete step 0 (*Hard rule — step 0*) before anything else in a new task.**
Then create a visible checklist (task-list/Todo)
before the first MCP call. **Your first file action is to write the evidence
ledger file to disk** —
`.aurix-ai/migration/<task>.json` (pick `<task>` as a short slug, e.g.
`nxp-blinky-tc375`) — using the file-write tool, then append to it at every phase.
**The ledger is mandatory: create the file even for a trivial one-LED port.** It
is a real file, not in-memory state; the report in step 17 is rendered from it, so
it must already exist on disk. On resume, read the existing ledger instead of
initializing it again, and apply the plan approval rules below.

1. **Create the migration task + ledger file.** Start only after the user
   replied to the step 0 notice. Write
   `.aurix-ai/migration/<task>.json` to disk (full schema under *Evidence
   ledger* below) with the request, constraints, and empty
   `capabilities`/`claims` arrays. Every later step appends to this same file.

2. **Establish the source inspection boundary before scanning.** Record the
   source origin, intended use, component permissions and path exceptions
   following *License / provenance governance* below. Use `project_scan`,
   `#codebase` or an index only if its scope stays within cleared paths;
   otherwise open individually cleared files. Apply the same boundary to
   later lookups and delegated work.
3. **Extract observable behaviour.** Inputs, outputs, timing, data flow, and
   exception/fault behaviour. This is the contract the port must satisfy.
4. **Analyse HW + SW dependencies.** Identify vendor / MCU / SDK using the
   identification hints below if needed. Check the active build configuration
   for peripherals, clocks, pins, ISR/DMA usage and external components.
5. **Match to AURIX device capability.** Select a target device (ask if not given
   — Hard rule 6; do not guess). Verify each capability with `aurix-illd-lookup`.
6. **Emit a feasibility grade** per capability and overall (5 levels below), each
   with evidence, assumptions, risks and confidence — written to the ledger.
7. **Write the reviewable design.** Save `.aurix-ai/migration/<task>-plan.md`
   beside the ledger using the inline template below. For assessment-only work,
   report the findings at step 17 without asking for implementation approval.
   If a required behaviour is `NOT_SUPPORTED` or `INSUFFICIENT_EVIDENCE`, list
   the blocker, missing evidence and possible scope/target changes; go to
   step 17 rather than offering to execute the blocked design.
8. **Stop for plan approval.** Show the path, revision, scope, ownership and
   risks. Offer **Approve this revision / Revise / Stop**, then wait as
   described in *Waiting for a user decision*. Until approved,
   do not scaffold, write application code, build, or access hardware. Apply
   the same gate to a one-LED demo.
9. **Create a dedicated project folder — never scaffold at the workspace root.**
   Call `ads_create_project` with `workspace` = a **new subfolder** named
   `aurix-port-<task>/` (reuse the ledger `<task>` slug). All generated output
   (`Libraries/iLLD`, `Configurations`, `Lcf`, the Makefile, sources) must land
   **inside that subfolder** — never in the workspace root, and never inside the
   source-vendor sources (their SDK/linker/startup cause link errors). Copy only your
   new AURIX `.c`/`.h` into that subfolder.
10. **Implement.** Re-implement the behaviour with iLLD, per the concept map;
    verify every signature/struct/pin against iLLD headers (`examples_*`,
    `aurix-illd-lookup`). Apply the component decisions to official example
    reuse (Hard rule 5); record the origin and notices of code actually used.
11. **Static check** → **12. Build** — run `build_run` with `workspace` set to the
    `aurix-port-<task>/` folder (first-error-first, max 3 repairs; missing iLLD ⇒
    `illd_provision`; `-mcpu` error ⇒ re-scaffold).
13. **Pre-flash diagnostics.** For build-only requests, skip steps 13-16 and
    report the build outcome at step 17. Otherwise run the checklist before asking
    to flash. (Until a `flash.preflight` MCP tool exists, verify verbally and
    report any item you could not confirm.)
14. **Select the matching board**, then **15. Flash** (`flash_program`). The local
    confirmation dialog authorizes one write only. If declined, stop here; do not
    retry or start a debugger download. If the
    user said *build only* / *do not flash*, stop after build and report the ELF.
16. **Runtime verification when requested.** Follow
    `aurix-debug-workflow` from the AURIX TCF Debugger using AURIX Debug MCP
    for L5. Reuse a suitable session or prepare an authorized startup; separate
    programming in step 15 does not skip startup flashing. Omit the removed
    `flash` input and follow the Debug Skill's preservation and full-erase
    authorization rules. Tool
    availability alone does not authorize verification on a build-only or
    flash-only task. If tools are not obtained, follow the tool discovery
    rule in the workspace instructions and record the gap without claiming L5.
    When the user supplies later evidence (L5/L6 results, waveform/timing/bandwidth confirmed), **update
    the ledger** (`verificationReached` + a new claim) **and re-render
    `PORTING_REPORT.md`** so every affected part reflects the new result — including
    `verificationReached`, the Verification section, and any "to verify on HW" items
    that are now confirmed. Raise the level as far as evidence allows (see L0–L6).
17. **Write `PORTING_REPORT.md` to the workspace root** — an actual file, using
    the file-write tool, rendered from the on-disk ledger (not an ad-hoc chat
    summary). Confirm `.aurix-ai/migration/<task>.json` is current first. **Always
    write this file — even on NO-GO, INSUFFICIENT_EVIDENCE, or build-only.** Do
    not write it while a user decision is pending, such as plan approval; a
    pending decision is not an outcome. The
    task is complete only when **both** the ledger JSON **and** `PORTING_REPORT.md`
    exist on disk; do not report success until both files are written. Include the
    AURIX-vs-source comparison section only if the port is non-trivial (see
    *AURIX-vs-source comparison* below); for a trivial single-peripheral demo,
    omit it with a one-line note.

    **Close the task in chat.** After all tool calls have finished, send a final
    user-facing reply with no further tool calls. Lead with the outcome of the
    authorized scope (completed, stopped, blocked or failed). Link the report
    and any actual deliverable, such as the built ELF; if an expected artifact
    is missing, say so. State the highest verification level supported by
    evidence, what remains unverified, and one concrete next step.
    For a successful build-only port, say the build is complete but the image
    was not flashed or tested on hardware. Present board testing as optional;
    do not initiate it or require another confirmation to finish the build-only
    task. If a nonessential tool fails after an earlier progress summary, keep
    the migration outcome first and mention the failure only as a brief note
    if relevant. Neither a progress message nor a report on disk is the handoff.

## Reviewable migration plan

The plan describes intended work, not test results. Keep a trivial port to one
behaviour row and one implementation step. For a larger port, organize rows by
observable behaviour across peripherals, not by driver initialization.

```markdown
# Migration plan: <task> | revision <n> | <pending / approved>
- Source: <project, active build configuration and evidence>
- Target: <part, package, board and hardware revision>
- Scope: <requested implementation/build limits>; excluded: <features>

| Behaviour ID | Required behaviour and source evidence | AURIX implementation and trade-off | Acceptance test (initially untested) |
|---|---|---|---|
| B1 | Input/output; measured on source, inferred from code, or agreed with user; cite basis | Functional path; equivalent, approximate or trade-off | Stimulus, equipment, observation point, expected result and tolerance if specified |

| Path / component | Basis and intended use | Planned handling | Behaviour ID / evidence gap |
|---|---|---|---|
| <scope and file exceptions> | <notice or authorization reference; use it covers> | <inspect only, exclude without reading, reimplement from permitted specs, or await rights-holder clarification> | <affected IDs and missing evidence, if any> |

## Resources and constraints
<Source signal -> target pin; peripheral, ISR, DMA, buffer/cache and core owners.
Include applicable Flash/RAM budgets, evidence, risks and blockers.>

## Implementation order
<Dependency-ordered steps referencing behaviour IDs.>
```

Keep IDs stable across revisions; do not recycle a removed ID. Mark unknowns
and their impact. Use an observable pass condition rather than inventing a
numerical tolerance. For example, if the active source config emits one UART
frame per 64 ADC samples, map timer trigger -> ADC -> DMA buffer/owner -> UART.
With a known input sequence, capture frames and check count, sample order and
missing frames. A DMA interrupt or successful build does not pass that test.

### Approval and recovery

- **Approve:** Start with revision 1 pending. Re-read the on-disk proposal;
  approve only the revision and content explicitly accepted by the user. If it
  differs from what was presented, show the changes instead. On acceptance,
  mark its header approved and record the revision and an exact copy of the
  approved file text (including scope and header) in the ledger. Only then
  proceed to step 9. This does not authorize flash, debug or hardware tests.
- **Revise:** Accept verbal changes or direct file edits. Read the file before
  writing; summarize the delta against the last presented or approved plan,
  update affected resources, steps and tests, increment the revision and mark
  it pending. Retain the old approval as history, not permission. For example,
  removing UART releases its pins/ISR and retires its output test; agree how
  to observe the remaining ADC/DMA behaviour. Present the new revision again.
  If a change in paths, intended use (e.g. internal demo to customer delivery)
  or authorization affects component handling, pause that action, recheck its
  basis and revise the plan. Approval cannot grant missing rights.
- **Stop:** Record `stopped` and the reason, preserve the plan and ledger, and
  report actual progress at step 17. Do not start or continue implementation.
- **Resume:** Before any further implementation, compare the complete plan on
  disk with the approved snapshot, not just its revision label. Proceed only
  with `approvalStatus: approved`, matching revisions and identical contents.
  If the file, snapshot or approval record is missing (including legacy tasks),
  reconstruct a pending proposal from available evidence and request review.
  If content differs, preserve the edits and follow **Revise**. Never infer
  approval from chat history or an existing project. A stopped task stays
  stopped unless the user reopens it for review.

## Feasibility levels (not just yes/no)

- `SUPPORTED_DIRECTLY` — AURIX + iLLD cover it with equivalent peripherals.
- `SUPPORTED_WITH_ADAPTATION` — achievable by re-architecting (different
  peripheral, pin, or software approach).
- `SUPPORTED_WITH_EXTERNAL_HARDWARE` — needs an added component (transceiver,
  PHY, level shifter, external ADC, etc.).
- `INSUFFICIENT_EVIDENCE` — cannot decide yet; state exactly what is missing.
- `NOT_SUPPORTED` — a required capability has no AURIX path on the target device;
  name the blocker and, if known, an AURIX device that would support it.

Every conclusion carries **evidence, assumptions, risks, confidence**.

## Resource-ownership check (do this before design approval)

Structure ownership explicitly — this is where AURIX ports fail silently:

| Resource | Owner (core/module) | Notes / conflicts |
|---|---|---|
| Peripheral instances | | overlap across cores? |
| ISR / interrupt priorities | | vector/SRC assignment, priority clashes |
| DMA channels | | channel ownership, triggers |
| Pins / ports | | alt-function, board mapping |
| Shared memory / buffers | | which core writes, sync |
| Cache regions | | coherency / non-cached buffers for DMA |
| CPU cores | | who runs what; no cross-core register writes |

Cross-core register access, unowned ISR handling, or DMA/pin double-ownership
must be caught here — not at runtime.

## Evidence ledger

**Mandatory, on-disk file** at `.aurix-ai/migration/<task>.json`. Create it in
step 1 and append at every phase. The report (step 17) is a rendered view of this
file — if the file does not exist, the port is not complete. Full schema:

```json
{
  "task": "nxp-blinky-tc375",
  "source": { "vendor": "NXP", "mcu": "S32K144", "sdk": "MCUXpresso",
              "license": "<license>", "use": "<permitted use>" },
  "components": [
    { "path": "app/", "exceptions": [], "basis": "<authorization reference>",
      "intendedUse": "internal evaluation", "handling": "inspect only; do not copy",
      "behaviourIds": ["B1"], "gap": null }
  ],
  "actualProvenance": [],
  "target": "KIT_A2G_TC375_LITE",
  "planPath": ".aurix-ai/migration/nxp-blinky-tc375-plan.md",
  "planRevision": 1,
  "approvedRevision": null,
  "approvalStatus": "pending",
  "approvedPlanSnapshot": null,
  "overallFeasibility": "SUPPORTED_DIRECTLY",
  "verificationReached": "L0",
  "capabilities": [
    { "name": "LED GPIO output", "sourceApi": "GPIO_PinWrite",
      "aurixIlld": "IfxPort", "level": "SUPPORTED_DIRECTLY" }
  ],
  "claims": [
    { "behaviourId": "B1", "claim": "LED meets the planned blink pattern",
      "status": "untested", "evidence": [] }
  ]
}
```

Set `planRevision` to null until the first draft is written. Keep the approved
snapshot and revision null until approval; use `pending`, `approved` or `stopped`
for `approvalStatus`. Record implementation deviations against the approved
revision. A change to target, behaviour, resource mapping or acceptance criteria
requires **Revise** before continuing. For each behaviour ID record the result
(`untested`, `passed` or `failed`) and the observations that justify it.
Each evidence-backed claim records evidence, status and confidence. Add a claim as each phase
produces evidence (capability match, build success, flash success, debugger).

Keep `source` as a project summary, not a blanket grant. Register `components`
at step 2; link their behaviour IDs when drafting the plan and render the
handling table from those records. Store references, not restricted code or
full authorization documents. Update `actualProvenance` during execution with
the delivered files, their origins and applicable notices, and the affected
behaviours for any exclusions; do not populate it from a list of candidates.

## Verification levels (flash success != demo success)

- **L0** capability & documentation match
- **L1** design & resource-ownership check pass
- **L2** static check pass
- **L3** build success
- **L4** flash success
- **L5** debugger observes the requested assertions (AURIX Debug MCP `debug_*`)
- **L6** external instrument confirms waveform / bandwidth / timing (user-only)

Report the highest level reached. L4 alone does not mean the demo runs. The report
is a **live view of the ledger** — whenever verification evidence changes (e.g. the
user confirms L6 after the initial run), update the ledger and **re-render the whole
`PORTING_REPORT.md`**; never leave any part of the report stale or contradicting
the latest evidence.

## Pre-flash diagnostics (prerequisite checklist)

Confirm before flashing (verbally until a dedicated MCP checker exists): Makefile
and ELF present · debug probe connected · `icas` service running · Flasher path &
version · target chip matches the selected device · chip is connectable · user
authorised the flash. Report any item you could not verify.

## Waiting for a user decision

Plan approval (step 8) and any other question this workflow asks the user
are decisions. For each one:

1. Put the full question and its options in a chat reply, then end your turn
   and wait for the user's next message. This is the required way to wait.
2. A question or form tool is optional, as an addition to that chat reply.
   If it fails, is unavailable, times out or returns no answer, that is not
   a decision: do not treat it as approval, stop or skip, and do not continue
   to later steps. Make sure the question is in chat and end your turn.
3. Only an explicit user answer counts. Record it in the ledger before
   acting on it.

While a decision is pending, do not write `PORTING_REPORT.md` and do not
start any later step. The flash confirmation dialog in step 14 is handled by
`flash_program` itself and follows the rules of that step.

## License / provenance governance

Start with user-specified restrictions and accessible top-level licenses,
third-party manifests, component notices or authorization references. Group
paths covered by the same terms; a file-specific restriction takes precedence.
Check headers or SPDX identifiers only inside files cleared for inspection.
A missing header is not permission, and an SPDX match is not a legal review.
Ask about the intended use only if it is unclear and changes the decision.

Permission for local inspection is not permission to send content to an
external AI service. If a component is local-only or otherwise restricted
from AI processing, note that restriction in its existing plan-table entry.
Before opening, searching or indexing the material, confirm that the configured
agent, tools and model meet the restriction. If that cannot be confirmed, leave
the material unread; use an interface specification or behaviour description
explicitly cleared for the current model instead. Do not ask the user to paste
restricted code. This check does not add a per-file approval for unrestricted
material.

Distinguish inspection, copying/adaptation and delivery/redistribution. A
no-copy restriction does not by itself forbid reading; permission to read
does not authorize porting. Do not copy source-vendor code into the AURIX
project. If an action is prohibited or its permission unclear, withhold that
action for that component. If inspection is not cleared, do not open, search
or index its implementation, even to identify its license. Neither "continue",
"internal demo", project approval nor this repository's license overrides
component restrictions.

Continue independent analysis on permitted material. Establish source
behaviour from permitted interface specifications, user descriptions or
existing source-board observations; use AURIX documentation for the target,
not as evidence of what the source did. If a CAN specification establishes a
transmit period but not fault recovery, record recovery as an evidence gap.
For a required behaviour, follow step 7 rather than silently dropping it.

## Source SDK identification hints (permitted inputs only)

Prefer project metadata and dependency manifests. Use the identifiers below
only in files already cleared for inspection, and stop once the SDK is
identified. A match does not prove a driver is in the active build or grant
permission to inspect, copy or port its implementation.

- **NXP** — MCUXpresso: `fsl_*.h`, `GPIO_PinWrite`, `CLOCK_*`, `SDK_DelayAtLeastUs`,
  `FLEXCAN_*`, `LPUART_*`, `LPSPI_*`, `edma_*`. S32 SDK: `Siul2_*`, `PINS_DRV_*`,
  `FLEXCAN_DRV_*`, `.mex` config.
- **ST** — SPC5 / Chorus / Stellar: `spc5*`, `SIUL2`, `LINFlexD`, `DSPI`. (STM32
  HAL: `HAL_GPIO_*`, `stm32*_hal.h`, `TIM_HandleTypeDef`.)
- **Renesas** — RH850: `r_*`, e2 studio / SC, `Port`, `TAUB/TAUD`, `RLIN3`, `CSIH`,
  `RS-CANFD`. RA/RX FSP: `R_IOPORT_*`, `R_GPT_*`, `R_SCI_*`, `R_SPI_*`.
- **TI** — Hercules TMS570/RM (HALCoGen): `gioSetBit`, `sciSend`, `hetInit`,
  `canTransmit`. C2000: `GPIO_writePin`, `EPWM_*`, `SCI_*`, `driverlib`.

## Peripheral concept map -> AURIX iLLD

| Source concept (NXP / ST / Renesas / TI) | AURIX iLLD |
|---|---|
| GPIO / Port / SIUL2 / gio | `IfxPort` |
| PWM / timer output — eMIOS, FTM, ePWM, GPT, TAUx, HET | `IfxGtm_Tom`, `IfxGtm_Atom` |
| UART — LPUART, LINFlexD, SCI, RLIN3, R_SCI | `IfxAsclin_Asc` |
| SPI — LPSPI, DSPI, CSIH, R_SPI | `IfxQspi_SpiMaster` |
| I2C — LPI2C, IIC | `IfxI2c` |
| ADC — ADC ETC, EQADC, SARADC | `IfxEvadc_Adc`, `IfxEdsadc` |
| CAN / CAN-FD — FlexCAN, M_CAN, RS-CANFD, DCAN | `IfxCan` (MCMCAN) |
| DMA — eDMA, DMA | `IfxDma` |
| Clock / RCC / CGM / MC_CGM | `IfxScuCcu` |
| Interrupt — NVIC, INTC | `IfxSrc` + CPU ISR (`IFX_INTERRUPT`) |
| Ethernet — ENET, GMAC | `IfxGeth` |
| Watchdog | `IfxScuWdt` |
| Delay / busy-wait | `wait()` / `IfxStm` |

Module names differ across AURIX families (`TC2xx`/`TC3xx`/`TC4xx`) — always
confirm for the *target* device before writing code.

## AURIX-vs-source comparison (conditional)

Add a comparison of our AURIX port against the original source-vendor demo **only
when the port is non-trivial**. Non-trivial = any of: ≥2 peripherals/subsystems,
multicore, DMA, a comms/networking peripheral (UART/SPI/I2C/CAN/Ethernet), a
real-time/timing constraint, safety relevance, or any capability graded below
`SUPPORTED_DIRECTLY`. For a trivial single-peripheral demo (e.g. blinky, one GPIO
toggle), **omit it** and add a one-line note ("trivial demo; comparison omitted").

Keep it **evidence-based and honest — not marketing**. Only claim an AURIX
advantage the port actually uses or benefits from; record each point in the ledger
with evidence/confidence. Cover both sides:
- **Advantages leveraged** by the AURIX port (e.g. lockstep safety cores, extra
  cores, GTM timer flexibility, EVADC/EDSADC, HSM, memory protection) — only if
  the port genuinely exercises or gains from them.
- **Disadvantages / trade-offs** of the port (approximations, external hardware
  needed, more complex init, different pins, higher resource cost, items still to
  verify on hardware).

## `PORTING_REPORT.md` template (write this file to the workspace root, rendered from the ledger)

```markdown
# Cross-Vendor Migration Report

- **Source:** <vendor> <MCU> (<SDK>) — license: <license> / use: <permitted use>
- **Target:** <AURIX device / board>
- **Plan:** <path, current revision, approved revision or not approved, scope>
- **Overall feasibility:** SUPPORTED_DIRECTLY | SUPPORTED_WITH_ADAPTATION |
  SUPPORTED_WITH_EXTERNAL_HARDWARE | INSUFFICIENT_EVIDENCE | NOT_SUPPORTED
- **Verification reached:** L0..L6
- **Build:** success (<elf>) | failed | not attempted   **Flash:** success | not requested | failed

## Observable behaviour (the contract)
<inputs / outputs / timing / exception behaviour>

## Feasibility per capability
| Capability | Source API | AURIX iLLD | Level | Evidence | Confidence | Risk |
|---|---|---|---|---|---|---|

## Resource ownership
<peripheral / ISR / DMA / pin / shared-mem / cache / core table>

## Design decisions & trade-offs
<pin/clock/multi-core plan; equivalent vs approximate vs trade-off; example reuse;
implementation deviations from the approved revision>

## Verification
> **How to interpret this report:** A behaviour marked *passed* met its stated
> acceptance criteria under the recorded test conditions. That result does not
> establish equivalence under other conditions. A behaviour marked *untested*
> remains unverified, even if the project built and flashed successfully.
> Before distributing the port, review the provenance section and resolve any
> outstanding permissions for the intended use. This report is neither a legal
> review nor a safety certification.

| Behaviour ID | Passed / failed / untested | Observed result and evidence, or outstanding test |
|---|---|---|

<State what each level confirmed. Build-only leaves unobserved behaviours
untested; neither a planned test nor a successful build proves equivalence.>

## AURIX vs source (include only if non-trivial; else "trivial demo; comparison omitted")
| Aspect | Source demo | Our AURIX port | Note |
|---|---|---|---|
| Functional equivalence | | | |
| Advantages leveraged | | | |
| Trade-offs / disadvantages | | | |

## Provenance
<Separate newly written target code and concept mappings from code reused.
For each Infineon example actually used, cite its name, source, version or
revision, reused portion and applicable notices. Mark unknowns unconfirmed.
List excluded components and reasons. By behaviour ID, distinguish unknown
source behaviour from known behaviour not yet tested on target. State the
documented use and unresolved permissions; do not certify legal compliance,
production rights or clean-room status.>

## Open items / NO-GO reason
<blockers, missing evidence, or an AURIX device that would support it>
```
