#!/usr/bin/env python3
"""Executable contracts for rules that used to live in AGENTS.md prose.

Each check is intentionally small and deterministic.  `make check` runs this
script, so a rule that is listed here regresses as a failing check instead of
as a paragraph that future agents may or may not read.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CORE_SRC = ROOT / "Core" / "Src"
CORE_INC = ROOT / "Core" / "Inc"


class ContractFailure(Exception):
    pass


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def makefile_var(source: str, name: str) -> str:
    match = re.search(
        r"(?m)^" + re.escape(name) + r"[ \t]*=[ \t]*((?:[^\n]*\\\n)*[^\n]*)",
        source,
    )
    if not match:
        raise ContractFailure("Makefile: missing %s" % name)
    return match.group(1).replace("\\\n", " ")


def strip_c(source: str) -> str:
    """Remove comments and literals, preserving line structure."""
    out: list[str] = []
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and source[i] != "\n":
                i += 1
        elif ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                if source[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
        elif ch in ('"', "'"):
            quote = ch
            out.append(quote)
            i += 1
            while i < n:
                if source[i] == "\\":
                    i += 2
                    continue
                if source[i] == quote:
                    out.append(quote)
                    i += 1
                    break
                if source[i] == "\n":
                    out.append("\n")
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def function_body(code: str, name: str) -> str:
    """Return the body of a C function definition (code already stripped)."""
    for match in re.finditer(r"\b" + re.escape(name) + r"\s*\(", code):
        i = match.end()
        parens = 1
        while i < len(code) and parens:
            if code[i] == "(":
                parens += 1
            elif code[i] == ")":
                parens -= 1
            i += 1
        while i < len(code) and code[i].isspace():
            i += 1
        if i >= len(code) or code[i] != "{":
            continue
        start = i + 1
        depth = 1
        i += 1
        while i < len(code) and depth:
            if code[i] == "{":
                depth += 1
            elif code[i] == "}":
                depth -= 1
            i += 1
        if depth == 0:
            return code[start : i - 1]
    raise ContractFailure("C source: function definition not found: %s" % name)


KEYWORDS = {
    "if",
    "else",
    "for",
    "while",
    "do",
    "switch",
    "case",
    "return",
    "sizeof",
    "defined",
    "_Static_assert",
}


def calls_in(body: str) -> list[str]:
    return [
        name
        for name in re.findall(r"\b([A-Za-z_]\w*)\s*\(", body)
        if name not in KEYWORDS
    ]


def check_legacy_removed() -> list[str]:
    issues = []
    forbidden_paths = [
        "motorcontrol.ioc",
        ".cproject",
        ".project",
        ".mxproject",
        "Core/Inc/stm32f4xx_hal_conf.h",
        "Drivers/CMSIS/device/startup/startup_n32h473_EWARM.s",
        "STM32F446RETX_FLASH.ld",
        "STM32F446RETX_RAM.ld",
    ]
    for path in forbidden_paths:
        if (ROOT / path).exists():
            issues.append("deleted upstream file restored: %s" % path)

    banned = [
        r"\bHAL_[A-Za-z0-9_]+\b",
        r"\bstm32f4[A-Za-z0-9_]*\b",
        r"\bDRV8323\b",
        r"\bdrv_enable_gd\b",
        r"\bdrv_disable_gd\b",
        r"\bTIM1\s*->\s*BDTR\b",
    ]
    for path in sorted(CORE_SRC.glob("*.c")) + sorted(CORE_INC.glob("*.h")):
        code = strip_c(path.read_text(encoding="utf-8", errors="replace"))
        for pattern in banned:
            found = re.search(pattern, code, flags=re.IGNORECASE if "stm32" in pattern else 0)
            if found:
                issues.append("%s: active legacy symbol %r" % (rel(path), found.group(0)))
    return issues


def check_host_tests_wired() -> list[str]:
    issues = []
    makefile = text("Makefile")
    for path in sorted((ROOT / "tools").glob("test_*.c")):
        if path.name not in makefile:
            issues.append("%s is not wired into a Makefile target" % rel(path))
    for path in sorted((ROOT / "tools").glob("test_*.py")):
        if path.name not in makefile:
            issues.append("%s is not wired into a Makefile target" % rel(path))
    return issues


def check_text_links() -> list[str]:
    """Relative markdown links in the agent docs must resolve."""
    issues = []
    docs = [
        ROOT / "AGENTS.md",
        ROOT / "docs" / "research" / "deadtime_compensation.md",
        ROOT / "README.md",
        ROOT / "docs" / "README.md",
        ROOT / "docs" / "DEV.md",
        ROOT / "docs" / "USER.md",
        ROOT / "tools" / "rmc" / "README.md",
        ROOT / "tools" / "rmc" / "web" / "README.md",
        ROOT / "tools" / "lerobot_robot_cyberbeast" / "README.md",
        ROOT / "tools" / "agent_audit" / "README.md",
    ]
    for path in docs:
        if not path.exists():
            continue
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", source):
            target = match.group(1).split("#", 1)[0]
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            if not (path.parent / target).exists():
                issues.append("%s: broken link %s" % (rel(path), target))
    return issues



PROJECT = ROOT / "hpm_mctrl/mctrl/hpm6e00evk_flash_xip_debug/segger_embedded_studio/fix_duty_cycle.emProject"


def check_source_parity() -> list[str]:
    tree = ET.parse(PROJECT)
    paths = [(PROJECT.parent / el.attrib["file_name"].replace("\\", "/")).resolve()
             for el in tree.iter("file") if el.attrib.get("file_name", "").endswith(".c")]
    core_files = set(CORE_SRC.glob("*.c"))
    # These are unused platform/USB support files in the HPM port.
    excluded = {"syscalls.c", "sysmem.c", "slcan.c", "slcan_codec.c"}
    required = {p.resolve() for p in core_files if p.name not in excluded}
    issues = ["SES missing " + rel(p) for p in sorted(required - set(paths))]
    issues.extend("SES source missing: " + str(p) for p in paths if not p.is_file())
    return issues


def check_isr_contract() -> list[str]:
    issues = []
    handler = function_body(strip_c(text("Core/Src/main.c")), "AdcFocIsr")
    calls = calls_in(handler)
    expected = ["motor_watchdog_feed", "analog_sample", "check_faults",
                "ps_finish_sample", "ps_update_pll", "run_fsm", "can_proto_tick"]
    if any(name not in calls for name in expected) or [calls.index(name) for name in expected if name in calls] != sorted(calls.index(name) for name in expected if name in calls):
        issues.append("AdcFocIsr: control call order changed")
    paths = {"AdcFocIsr": "main.c", "run_fsm": "fsm.c", "analog_sample": "foc.c",
             "check_faults": "foc.c", "commutate": "foc.c", "motion_control": "motion.c",
             "ps_finish_sample": "position_sensor.c"}
    banned = {"printf", "myprintf", "fprintf", "sprintf", "snprintf", "puts",
              "preference_writer_save", "preference_writer_erase", "rom_xpi_nor_erase",
              "rom_xpi_nor_program", "board_delay_ms", "stall_poll", "overload_poll"}
    for name, file in paths.items():
        body = function_body(strip_c(text("Core/Src/" + file)), name)
        issues.extend(name + ": incompatible ISR call " + call
                      for call in calls_in(body) if call in banned)
    return issues


def check_flash_ownership() -> list[str]:
    issues = []
    for path in CORE_SRC.glob("*.c"):
        code = strip_c(path.read_text(encoding="utf-8"))
        if path.name != "preference_writer.c" and re.search(r"\brom_xpi_nor_(?:erase|program)\s*\(", code):
            issues.append(rel(path) + ": direct flash write")
    body = function_body(strip_c(text("Core/Src/preference_writer.c")), "preference_writer_save")
    required = ["motor_irq_save", "motor_watchdog_feed", "rom_xpi_nor_erase",
                "rom_xpi_nor_program", "motor_irq_restore", "block_valid"]
    calls = calls_in(body)
    if any(name not in calls for name in required) or [calls.index(name) for name in required if name in calls] != sorted(calls.index(name) for name in required if name in calls):
        issues.append("preference_writer_save: flash write protection sequence changed")
    return issues


def check_memory_layout() -> list[str]:
    project = PROJECT.read_text(encoding="utf-8")
    linker = text("hpm_mctrl/mctrl/hpm_sdk/soc/HPM6E00/HPM6E80/toolchains/segger/flash_xip.icf")
    prefs = text("Core/Src/preference_writer.c")
    match = re.search(r"_flash_size=(0x[0-9a-fA-F]+)", project)
    sectors = re.search(r"sector_addr\[2\]\s*=\s*\{\s*(0x[0-9a-fA-F]+)U?,\s*(0x[0-9a-fA-F]+)U?\s*\}", prefs)
    page = re.search(r"#define\s+PREFS_PAGE_SIZE\s+(\d+)u?", prefs)
    if not match or not sectors or not page:
        return ["HPM flash layout definitions missing"]
    first, second = (int(x, 16) for x in sectors.groups())
    size = int(page.group(1))
    if "from 0x80003000 size _flash_size - 0x3000" not in linker:
        return ["HPM flash region definition changed"]
    if 0x80000000 + int(match.group(1), 16) > first or second != first + size or second + size > 0x80400000:
        return ["HPM application/config flash overlap or invalid slot layout"]
    return []


def check_docs_versions() -> list[str]:
    main = text("Core/Inc/main.h")
    version = ".".join(re.search(r"#define\s+FW_VERSION_" + key + r"\s+(\d+)", main).group(1)
                       for key in ("MAJOR", "MINOR", "REVISION"))
    return [] if "**" + version + "**" in text("docs/README.md") else ["docs/README.md firmware version is stale"]


CHECKS = {
    "source-parity": check_source_parity,
    "legacy-removed": check_legacy_removed,
    "isr-contract": check_isr_contract,
    "flash-ownership": check_flash_ownership,
    "host-tests-wired": check_host_tests_wired,
    "memory-layout": check_memory_layout,
    "text-links": check_text_links,
    "docs-versions": check_docs_versions,
}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(CHECKS))
        return 0
    failed = False
    for name, check in CHECKS.items():
        try:
            issues = check()
        except (ContractFailure, OSError, ValueError) as exc:
            issues = [str(exc)]
        print(("FAIL " if issues else "ok   ") + name)
        for issue in issues:
            print("  - " + issue)
        failed |= bool(issues)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
