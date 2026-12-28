"""Call choices. Only explicit changes and picked basenames belong in the settings file."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

START = ("off", "ask")
END = ("auto", "ask", "off")
BROWSERS = "Browsers"


@dataclass(frozen=True)
class Program:
    name: str
    files: dict[str, str]
    places: tuple[str, ...] = ()
    group: str = "first"


# Seen on Windows on 28 December 2026 (including package contents, not
# necessarily a running call). Paths are specific locations below standard roots.
PROGRAMS = (
    Program(BROWSERS, {}),
    Program("Chrome", {"chrome.exe": "seen"}, ("Google/Chrome/Application",), "browser"),
    Program("Edge", {"msedge.exe": "seen"}, ("Microsoft/Edge/Application",), "browser"),
    Program("Firefox", {"firefox.exe": "seen"}, ("Mozilla Firefox",), "browser"),
    Program("Brave", {"brave.exe": "expected"}, ("BraveSoftware/Brave-Browser/Application",), "browser"),
    Program("Opera", {"opera.exe": "expected"}, ("Programs/Opera", "Opera"), "browser"),
    Program("Vivaldi", {"vivaldi.exe": "expected"}, ("Vivaldi/Application",), "browser"),
    Program("Zoom", {"zoom.exe": "seen"}, ("Zoom/bin",)),
    Program("Microsoft Teams", {"ms-teams.exe": "seen", "teams.exe": "expected"}, ("Microsoft/Teams/current",)),
    Program("Slack", {"slack.exe": "seen"}, ("slack",)),
    Program("WhatsApp", {"whatsapp.root.exe": "seen", "whatsapp.exe": "expected"}, ("WhatsApp",)),
    Program("Proton Meet", {"proton meet.exe": "expected", "protonmeet.exe": "expected"}, ("Programs/Proton Meet", "Proton/Meet")),
    Program("Discord", {"discord.exe": "seen"}, ("Discord",)),
    Program("Webex", {"webex.exe": "expected", "ciscocollabhost.exe": "expected", "webexhost.exe": "expected"},
            ("Cisco Spark", "Cisco Webex"), "more"),
    Program("Signal", {"signal.exe": "expected"}, ("Programs/signal-desktop",), "more"),
    Program("Telegram", {"telegram.exe": "seen"}, ("Telegram Desktop",), "more"),
    Program("GoTo Meeting", {"gotomeeting.exe": "expected", "goto.exe": "expected"}, ("GoTo", "Programs/GoTo"), "more"),
    Program("RingCentral", {"ringcentral.exe": "expected"}, ("Programs/RingCentral", "RingCentral"), "more"),
    Program("Jitsi Meet", {"jitsi meet.exe": "expected"}, ("Programs/Jitsi Meet",), "more"),
    Program("Element", {"element.exe": "expected"}, ("Programs/Element", "Element"), "more"),
    Program("Viber", {"viber.exe": "expected"}, ("Viber",), "more"),
    Program("Skype for Business", {"lync.exe": "expected"}, ("Microsoft Office/root/Office16",), "more"),
)
BY_FILE = {file: p for p in PROGRAMS for file in p.files}
KNOWN = {p.name for p in PROGRAMS}
SELF = {"python.exe", "pythonw.exe", "lca.exe", "local call assistant.exe",
        "local-call-assistant.exe", Path(sys.executable).name.casefold()}
FILE = re.compile(r'[^<>:"/\\|?*\x00-\x1f\x7f-\x9f\ud800-\udfff]{1,250}\.exe')


def pickable(file: str) -> bool:
    return bool(FILE.fullmatch(file) and file == file.casefold() and file not in SELF
                and file not in BY_FILE and file != "msedgewebview2.exe")


@dataclass(frozen=True)
class Rule:
    enabled: bool = True
    start: str = "same"
    end: str = "same"


def parse(lines: Any) -> dict[str, Rule]:
    result = {}
    if isinstance(lines, list) and len(lines) <= 128:
        for line in lines:
            if not isinstance(line, str) or line.count("|") != 3:
                break
            key, enabled, start, end = line.split("|")
            if (key in result or key not in KNOWN and not pickable(key)
                    or enabled not in ("on", "off") or start not in (*START, "same")
                    or end not in (*END, "same")):
                break
            result[key] = Rule(enabled == "on", start, end)
        else:
            return result
    raise ValueError("Check the program choices under [recording].")


def changes(current: dict[str, Rule], edits: Any, seen: dict[str, str]) -> list[str]:
    if not isinstance(edits, list):
        raise ValueError
    updated = current.copy()
    for key, rule in parse(edits).items():
        if key not in KNOWN and key not in current and key not in seen:
            raise ValueError
        if key in KNOWN and rule == Rule():
            updated.pop(key, None)
        else:
            updated[key] = rule
    return [f"{key}|{'on' if r.enabled else 'off'}|{r.start}|{r.end}" for key, r in updated.items()]


class Choices:
    def __init__(self, start: str, end: str, rules: dict[str, Rule]) -> None:
        self.rules = rules
        self.start, self.end = start, end

    def resolve(self, file: str) -> Rule:
        program = BY_FILE.get(file)
        if not program and (file not in self.rules or not pickable(file)):
            return Rule(False)
        group = program and program.group == "browser"
        parent = self.rules.get(BROWSERS, Rule()) if group else Rule()
        own = self.rules.get(program.name if program else file, Rule())
        start = own.start if own.start != "same" else parent.start
        end = own.end if own.end != "same" else parent.end
        return Rule(parent.enabled and own.enabled, self.start if start == "same" else start,
                    self.end if end == "same" else end)

    def watches(self) -> bool:
        return any(r.enabled and r.start == "ask" for r in
                   (self.resolve(f) for f in (*BY_FILE, *self.rules)))


def rows(rules: dict[str, Rule], seen: dict[str, str], found: set[str]) -> dict[str, Any]:
    present = {BY_FILE[f].name for f in found | seen.keys() if f in BY_FILE}
    if any(p.group == "browser" and p.name in present for p in PROGRAMS):
        present.add(BROWSERS)
    programs = []
    # Missing browsers still inherit the group and may have saved overrides.
    hidden_starts = set()
    for p in PROGRAMS:
        if p.group == "browser" and p.name not in present:
            rule = rules.get(p.name, Rule())
            if rule.enabled:
                hidden_starts.add(rule.start)
            continue
        programs.append(dict(name=p.name, group=p.group, found=p.name in present,
                             **vars(rules.get(p.name, Rule()))))
    for file, rule in rules.items():
        if pickable(file):
            programs.append(dict(name=file, group="first", found=file in seen or file in found, **vars(rule)))
    return {"rows": sorted(programs, key=lambda p: not p["found"]),
            "hidden_browser_starts": sorted(hidden_starts),
            "add": [{"file": f, "product": product} for f, product in seen.items()
                    if pickable(f) and f not in rules]}
