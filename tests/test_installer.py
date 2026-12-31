"""What the program does for the Windows installer (packaging/windows).

The installer itself is tried on GitHub's Windows machine (Test-Installer.ps1). Here:
the parts of the program it relies on, and that both mean the same names and numbers.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from local_call_assistant import cli
from local_call_assistant.config import CONFIG_ENV, load_config
from local_call_assistant.desktop import first_start, installed, starter
from local_call_assistant.web import app as app_module
from local_call_assistant.web.app import ALREADY_RUNNING, BEING_MAINTAINED

REPOSITORY = Path(__file__).resolve().parents[1]
PACKAGING = REPOSITORY / "packaging" / "windows"
STAND_IN_SECONDS = 60.0


def _bundle(name: str) -> str:
    found = re.search(rf"^\s*{name}\s*=\s*'([^']+)'", (PACKAGING / "Bundle.psd1").read_text(encoding="utf-8"),
                      re.MULTILINE)
    assert found, name
    return found.group(1)


def test_installer_and_program_mean_the_same_lock_and_the_same_answers() -> None:
    assert _bundle("MaintenanceMutex") == installed.MAINTENANCE_MUTEX
    assert _bundle("AppId") in installed.MAINTENANCE_MUTEX
    script = (PACKAGING / "installer.iss").read_text(encoding="utf-8")
    assert f"StillRecording = {starter.STILL_RECORDING};" in script
    assert f"StillWorking = {starter.STILL_WORKING};" in script
    assert f"StillEnding = {starter.STILL_ENDING};" in script
    # The start from the source folder asks the same way (launcher/windows/Common.ps1).
    common = (REPOSITORY / "launcher" / "windows" / "Common.ps1").read_text(encoding="ascii")
    for name, code in (("Ended", starter.ENDED), ("Recording", starter.STILL_RECORDING),
                       ("Working", starter.STILL_WORKING), ("NoAnswer", starter.NO_ANSWER),
                       ("Ending", starter.STILL_ENDING)):
        assert f"$script:Quit{name} = {code}\n" in common
    assert f"NotOpen = {starter.NOT_OPEN};" in script
    # Windows must never close the program by itself: that could cut off a recording.
    assert "CloseApplications=no" in script and "PrivilegesRequired=lowest" in script
    sections = re.findall(r"^\[(\w+)\]$", script, re.MULTILINE)
    assert sections == ["Setup", "Messages", "Tasks", "Files", "Icons", "Run", "InstallDelete",
                        "UninstallDelete", "Code"]
    # The installer never ends a process. The program is asked, and refuses while it records.
    assert "taskkill" not in script.lower() and "TerminateProcess" not in script
    # Nothing of the user's is deleted: only these folders of the program go.
    # What desktop/starter.py takes. -B: Python writes nothing into the program folder.
    assert "'-B -m local_call_assistant.desktop --quit --answer \"'" in script
    removed = re.findall(r'^Type: filesandordirs; Name: "\{app\}\\([^"]+)"', script, re.MULTILINE)
    assert sorted(removed) == ["cache", "parts", "parts.old", "parts.part", "program",
                               "program.gone", "program.new", "program.old"]
    # What Windows leaves when it is cut off while it copies: cleared before installing
    # and when removing.
    assert re.findall(r'^Type: files; Name: "\{app\}\\([^"]+)"', script, re.MULTILINE) == [
        "is-*.tmp", "is-*.tmp"]
    # The folder the program knows itself by is the one the installer makes. A new
    # version is copied beside it, never over the one in use.
    assert f'DestDir: "{{app}}\\{installed.PROGRAM_FOLDER}.new"' in script
    assert f'DestDir: "{{app}}\\{installed.PROGRAM_FOLDER}"' not in script
    build = (PACKAGING / "Build-Installer.ps1").read_text(encoding="utf-8")
    assert f"$stage = Join-Path $stageRoot '{installed.PROGRAM_FOLDER}'" in build
    assert f"'{installed.CODE_FOLDER}\\local_call_assistant'" in build
    assert f"(Join-Path $stage '{installed.PYTHON_FOLDER}')" in build


def test_the_path_file_of_the_bundled_python_matches_its_version() -> None:
    major, minor = _bundle("Version").split(".")[:2]
    assert _bundle("PathFile") == f"python{major}{minor}._pth"
    assert f"/{_bundle('Version')}/python-{_bundle('Version')}-embed-amd64.zip" in _bundle("Url")


def test_it_knows_when_the_installer_put_it_there(tmp_path: Path) -> None:
    folder = tmp_path / "Programs" / "Local Call Assistant"
    here = folder / "program" / "app" / "local_call_assistant" / "desktop" / "installed.py"
    python = folder / "program" / "python" / "pythonw.exe"
    assert installed.installed_into(here, python) == folder
    assert installed.installed_into(here, tmp_path / "other" / "python.exe") is None
    source = tmp_path / "checkout" / "src" / "local_call_assistant" / "desktop" / "installed.py"
    assert installed.installed_into(source, python) is None
    assert installed.installed_into(Path(here.anchor) / "installed.py", python) is None
    assert installed.program_folder() is None  # the tests run from the source folder
    assert installed.being_maintained() is False


def test_it_does_not_start_while_the_installer_works(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    told: list[str] = []
    monkeypatch.setattr(starter, "tell", told.append)
    monkeypatch.setattr(installed, "being_maintained", lambda: True)
    monkeypatch.setattr(starter, "serve", lambda *a, **k: pytest.fail("it started"))
    assert starter.main(["--home", str(tmp_path)]) == 1
    assert "installed, updated or removed right now" in told[0] and "Nothing was started" in told[0]


def test_meanwhile_a_click_only_brings_up_a_program_that_runs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Somebody has to get to a running recording to stop it. Nothing new starts, also
    # when that program ends in this very moment.
    brought: list[object] = []
    monkeypatch.setattr(starter, "tell", lambda text: pytest.fail(text))
    monkeypatch.setattr(installed, "being_maintained", lambda: True)
    monkeypatch.setattr(starter, "_is_running", lambda config: True)
    monkeypatch.setattr(starter, "serve", lambda *a, **k: pytest.fail("it started"))
    monkeypatch.setattr(starter, "bring_up", lambda config: brought.append(config) or 0)
    assert starter.main(["--home", str(tmp_path)]) == 0 and len(brought) == 1


def test_no_page_comes_up_while_the_installer_works_whoever_starts_it(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(installed, "being_maintained", lambda: True)
    config = load_config(tmp_path)
    assert app_module.serve(config, None, open_browser=False) == BEING_MAINTAINED  # type: ignore[arg-type]
    assert "being installed, updated or removed" in capsys.readouterr().err
    assert BEING_MAINTAINED not in (0, ALREADY_RUNNING, starter.STILL_RECORDING,
                                    starter.STILL_WORKING, starter.NO_ANSWER, starter.NOT_OPEN,
                                    starter.STILL_ENDING)
    assert not (tmp_path / "locks").exists()  # nothing was touched


def test_asked_to_end_it_never_shows_a_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The installer waits for the answer; a window would make it wait forever.
    monkeypatch.setattr(starter, "tell", lambda text: pytest.fail(text))

    def broken(config: object, anyway: bool, only: str | None = None) -> int:
        raise OSError("the folder cannot be read")

    monkeypatch.setattr(starter, "ask_to_end", broken)
    assert starter.main(["--home", str(tmp_path), "--quit"]) == starter.NO_ANSWER
    monkeypatch.setattr(starter, "_log", lambda root, text: (_ for _ in ()).throw(OSError("no log")))
    assert starter.main(["--home", str(tmp_path), "--quit"]) == starter.NO_ANSWER


def test_asked_to_end_it_answers_in_time_whatever_hangs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gave_up: list[bool] = []
    monkeypatch.setattr(starter, "QUIT_SECONDS", 0.05)
    monkeypatch.setattr(starter, "_give_up", lambda: gave_up.append(True))

    def hangs(config: object, anyway: bool, only: str | None = None) -> int:
        deadline = time.monotonic() + 5
        while not gave_up and time.monotonic() < deadline:
            time.sleep(0.01)
        return starter.ENDED

    monkeypatch.setattr(starter, "ask_to_end", hangs)
    starter.main(["--home", str(tmp_path), "--quit"])
    assert gave_up == [True]
    # One that answers in time is not ended from outside afterwards.
    gave_up.clear()
    monkeypatch.setattr(starter, "ask_to_end", lambda config, anyway, only=None: starter.ENDED)
    assert starter.main(["--home", str(tmp_path), "--quit"]) == starter.ENDED
    time.sleep(0.2)
    assert gave_up == []


def test_recordings_and_settings_inside_the_program_folder_are_refused(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    program = tmp_path / "Programs" / "Local Call Assistant"
    inside, outside = program / "parts" / "calls", tmp_path / "calls"
    for folder in (inside, outside):
        folder.mkdir(parents=True)
    assert starter._inside_the_program(load_config(inside)) is None  # not installed that way
    monkeypatch.setattr(installed, "program_folder", lambda: program)
    assert starter._inside_the_program(load_config(outside)) is None
    said = starter._inside_the_program(load_config(inside))
    assert said and str(inside) in said and "Nothing was started" in said and "outside" in said
    told: list[str] = []
    monkeypatch.setattr(starter, "tell", told.append)
    monkeypatch.setattr(starter, "run", lambda config, home: pytest.fail("it started"))
    assert starter.main(["--home", str(inside)]) == 2 and told == [said]
    # The settings file alone, with the recordings somewhere else.
    monkeypatch.setenv(CONFIG_ENV, str(program / "program" / "app" / "config.toml"))
    said = starter._inside_the_program(load_config(outside))
    assert said and said.startswith("Your settings file") and "config.toml" in said
    assert starter.main(["--home", str(outside)]) == 2 and told[-1] == said


def test_started_with_a_command_it_refuses_the_same(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    program = tmp_path / "Programs" / "Local Call Assistant"
    outside = tmp_path / "calls"
    outside.mkdir()
    monkeypatch.setattr(installed, "program_folder", lambda: program)
    assert cli.main(["--home", str(outside), "status"]) == 0
    capsys.readouterr()
    monkeypatch.setenv(CONFIG_ENV, str(program / "program" / "config.toml"))
    assert cli.main(["--home", str(outside), "status"]) == 2
    assert "Your settings file is set to a place inside the program folder" in capsys.readouterr().err
    monkeypatch.delenv(CONFIG_ENV)
    assert cli.main(["--home", str(program / "parts" / "calls"), "status"]) == 2
    assert not (program / "parts").exists()  # nothing was made there


def test_asked_to_end_it_can_leave_the_answer_in_a_file(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The installer does not wait for the process; it reads this file, for a limited time.
    data, answer = tmp_path / "data", tmp_path / "answer.txt"
    data.mkdir()
    assert starter.main(["--home", str(data), "--quit", "--answer", str(answer)]) == starter.ENDED
    assert answer.read_text(encoding="ascii") == str(starter.ENDED)
    assert list(data.iterdir()) == []  # asking writes nothing into the folder with recordings
    monkeypatch.setattr(starter, "ask_to_end", lambda config, anyway, only=None: starter.STILL_RECORDING)
    assert starter.main(["--home", str(data), "--quit", "--answer", str(answer)]) == starter.STILL_RECORDING
    assert answer.read_text(encoding="ascii") == str(starter.STILL_RECORDING)
    assert [entry.name for entry in tmp_path.iterdir() if entry.name.endswith(".part")] == []


@pytest.mark.skipif(os.name != "nt", reason="the lock is a Windows mutex")
def test_the_lock_of_the_installer_is_seen(monkeypatch: pytest.MonkeyPatch) -> None:
    name = installed.MAINTENANCE_MUTEX + ".test"  # never the real one: an installer may be at work
    assert installed.mutex_exists(name) is False
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.restype = ctypes.c_void_p
    held = kernel.CreateMutexW(None, False, name)
    try:
        assert held and installed.mutex_exists(name) is True
        monkeypatch.setattr(installed, "MAINTENANCE_MUTEX", name)
        assert installed.being_maintained() is False  # started from the source folder
        monkeypatch.setattr(installed, "program_folder", lambda: Path("C:/somewhere"))
        assert installed.being_maintained() is True
    finally:
        kernel.CloseHandle(ctypes.c_void_p(held))
    assert installed.mutex_exists(name) is False


def test_a_program_that_said_yes_and_needs_longer_is_not_one_that_does_not_answer(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = load_config(tmp_path)
    monkeypatch.setattr(starter, "_is_running", lambda config: True)
    monkeypatch.setattr(starter, "_sign_in", lambda config, port: "cookie")
    # The two stand-ins of the test on GitHub's machine end 34 and 75 seconds after they
    # were asked: between this wait and the installer's own, and after both.
    assert starter.END_SECONDS == 30.0
    monkeypatch.setattr(starter, "END_SECONDS", 0.0)
    codes = {starter.ENDED, starter.STILL_RECORDING, starter.STILL_WORKING, starter.NO_ANSWER,
             starter.NOT_OPEN, starter.STILL_ENDING}
    assert len(codes) == 6 and not codes & {1, 2}  # 1 and 2: the program itself failed

    def answers(what: BaseException | None):
        def post(port: int, path: str, body: dict, cookie: str | None) -> tuple[dict, None]:
            if what is not None:
                raise what
            return {}, None
        return post

    # It took the request: whoever asked closed it, and it is on its way out.
    monkeypatch.setattr(starter, "_post", answers(None))
    assert starter.ask_to_end(config, False) == starter.STILL_ENDING
    # It never took the request: nothing says that it will end.
    for failure in (OSError("refused"), starter.Refused(500, {}), starter.Refused(403, {})):
        monkeypatch.setattr(starter, "_post", answers(failure))
        assert starter.ask_to_end(config, False) == starter.NO_ANSWER
    # The installer opens such a program again once it is gone, and never beside it.
    script = (PACKAGING / "installer.iss").read_text(encoding="utf-8")
    assert "WasOpen := (Code = 0) or (Code = StillEnding);" in script
    slow = script[script.index("if Code = StillEnding then"):]
    assert slow.index("WasOpen := False;") < slow.index("was asked to close and is still finishing something")
    tried = (PACKAGING / "Test-Installer.ps1").read_text(encoding="ascii")
    assert "$EndsInTime = 34" in tried and "$EndsTooLate = 75" in tried
    assert "ClosingTries = 20;" in script  # about 10 seconds more, with 500 ms between two looks


def test_an_installer_ends_only_the_program_it_installed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Somebody runs the program from the source folder with the same recordings: an
    # update of the installed one leaves that alone.
    config = load_config(tmp_path)
    asked: list[str] = []
    monkeypatch.setattr(starter, "_is_running", lambda config: True)
    monkeypatch.setattr(starter, "_sign_in", lambda config, port: "cookie")
    monkeypatch.setattr(starter, "_post", lambda port, path, body, cookie: asked.append(path) or ({}, None))
    here = str(tmp_path / "Programs" / "Local Call Assistant")
    (tmp_path / starter.STATE_FILE).write_text(json.dumps({"pid": 1, "port": 8377, "program": None}))
    assert starter.ask_to_end(config, False, here) == starter.NOT_OPEN and asked == []
    (tmp_path / starter.STATE_FILE).write_text(json.dumps({"pid": 1, "port": 8377, "program": here}))
    monkeypatch.setattr(starter, "END_SECONDS", 0.0)
    assert starter.ask_to_end(config, False, here) == starter.STILL_ENDING and asked == ["/api/app/quit"]
    # Nothing open at all: the installer learns that too, so it opens nothing afterwards.
    monkeypatch.setattr(starter, "_is_running", lambda config: False)
    assert starter.ask_to_end(config, False, here) == starter.NOT_OPEN
    assert starter.ask_to_end(config, False) == starter.ENDED  # a script only wants it closed


def test_a_version_counts_only_after_every_file_was_checked() -> None:
    script = (PACKAGING / "installer.iss").read_text(encoding="ascii")
    files = script.split("[Files]")[1].split("[Icons]")[0]
    sources = re.findall(r'^Source: "([^"]+)"; (.*)$', files, re.MULTILINE)
    # The list with the checksums is the last entry and is not copied by Windows.
    assert sources[-1] == (r"{#Stage}\{#Manifest}", "Flags: dontcopy")
    # The installer writes no file of its own: no mark and no note that could be wrong.
    assert "SaveStringToFile" not in script
    # Each file against its checksum, and a list that was cut off does not pass.
    assert "GetSHA256OfFile(Path)" in script and "'end ' + IntToStr(Count)" in script
    # The new version is checked in its place, against the installer's list and its own;
    # a version that is found there later, against its own.
    assert "Result := Free and RenameSoon(Part(Coming), Part('')) and Loads();" in script
    assert "Result := Whole(Part(''), List)" in script
    assert "if Whole(Part(''), Part(FileList)) and Imports() then" in script
    # Windows renames the folder of a running program, so a rename proves nothing: the
    # programs in it must open for writing. Where the folder is first, so that a program
    # that runs never loses it, and once more under the other name.
    assert ("Result := Unused(Part(''), Patience) and RenameSoon(Part(''), Part(Name));\n"
            "  if Result and (not Unused(Part(Name), Patience)) then") in script
    assert r"Folder + '\uv\uv.exe'" in script  # a download of the speech parts counts too
    # Not one of the exit codes Inno Setup uses itself.
    assert int(re.search(r"NotCompleted = (\d+);", script).group(1)) > 8
    build = (PACKAGING / "Build-Installer.ps1").read_text(encoding="ascii")
    assert "'files.txt'" in build and "'/DManifest=files-wrong.txt'" in build
    assert '"end $($listed.Count)"' in build and "'/DLosesTheName=1'" in build
    assert "#ifndef LosesTheName" in script
    test = (PACKAGING / "Test-Installer.ps1").read_text(encoding="ascii")
    for name in ("program.old", "program.new", "program.gone"):
        assert f"'{name}'" in test
    assert "'/DLosesTheNameAtTheEnd=1'" in build and "#ifndef LosesTheNameAtTheEnd" in script
    workflow = (REPOSITORY / ".github" / "workflows" / "installer.yml").read_text(encoding="utf-8")
    for setup in ("-FailingSetup", "-FailingAtTheEndSetup", "-LosesTheNameSetup",
                  "-LosesTheNameAtTheEndSetup"):
        assert f"{setup} (" in workflow and f"]$" + f"{setup[1:]}" in test


def test_a_version_under_another_name_comes_back_only_if_it_is_whole() -> None:
    script = (PACKAGING / "installer.iss").read_text(encoding="ascii")
    repair = script.split("function Repair(): Integer;")[1].split("\nfunction ")[0]
    # After a power cut two versions can be there. One takes the place again only after
    # its own list was checked, and if neither passes, nothing is moved or deleted.
    assert "Result := Whole(Folder, Folder + FileList);" in script
    assert "and Sound(Part(Going)) then" in repair
    # The damaged one is moved aside with both looks at what runs, like every version.
    assert repair.index("if not Sound(Part(Before)) then") < repair.index("MoveAside(Coming)")
    assert "RenameSoon(Part(''), Part(Coming))" not in repair
    assert "Result := Unclear;" in repair and "Found = Unclear" in script
    for line in repair.splitlines():
        if "RenameSoon(Part(Before), Part(''))" in line:
            break
    else:
        raise AssertionError("the version before is never put back")
    # The programs a removal kept aside get their names back before that check. A copy
    # whose program is there is never deleted: which of the two is good is not known.
    assert "PutBackIn(Folder + '\\python');" in script and "'\\*.keep'" in script
    put_back = script.split("procedure PutBackIn(Dir: String);")[1].split("\nfunction ")[0]
    assert "DeleteFile" not in put_back
    # What a removal or a version before left goes only after a new version has taken
    # the place, and after an update that failed only a version that is in its place
    # counts as put back.
    why = script.split("function WhyNotNow(")[1].split("\nprocedure ")[0]
    assert "Discard(Part(Going))" not in why and "Discard(Part(Before))" not in why
    assert "else if DirExists(Part(Before)) or (not DirExists(Part(''))) then" in script
    # A new version that is all that is left takes the place, if it is whole. It is kept
    # even if it does not load, but then nobody is told that a version that works is back.
    assert "and DirExists(Part(Coming)) and Sound(Part(Coming)) then" in repair
    assert "else if not Imports() then" in repair and "Unproven := True;" in repair
    assert script.index("if Unproven then") < script.index("still there and works as it did")
    test = (PACKAGING / "Test-Installer.ps1").read_text(encoding="ascii")
    assert "'with nothing but a whole new version that never took its place'" in test


def test_only_its_own_folders_are_deleted_whole() -> None:
    script = (PACKAGING / "installer.iss").read_text(encoding="ascii")
    ours = script.split("function Ours(Folder: String): Boolean;")[1].split("\nfunction ")[0]
    # A folder with one of the program's names is deleted whole at some point, here or
    # when removing. Anything at its top that the installer does not bring is somebody's
    # and a reason to stop, for all four names.
    for kept in ("recordings", "manifests", "consent", "config.toml", "backup"):
        assert f"'{kept}'" not in ours
    # A folder is not taken for one of the installer's files, nor a file for a folder.
    folders, files = ours.split("if IsFolder then")[1].split("if not Known then")[0].split("else")
    for name in ("python", "app", "uv"):
        assert f"(Name = '{name}')" in folders and f"(Name = '{name}')" not in files
    assert "(Name = 'files.txt')" in files and ".txt" not in folders and "'.tmp'" in files
    assert ("  for I := 0 to 3 do\n"
            "    if (Result = '') and (not Ours(Part(Names[I]))) then") in script
    # Every name at the top of a version counts as the installer's.
    build = (PACKAGING / "Build-Installer.ps1").read_text(encoding="ascii")
    for name in ("requirements.txt", "requirements-gpu.txt", "call-assistant.ico",
                 "LICENSE.txt", "third-party.md", "files.txt", "python", "app", "uv"):
        assert f"'{name}'" in build or f"'{name}\\" in build or f"{name}'" in build, name
        assert f"(Name = '{name.lower()}')" in ours, name
    # The note of the installer before this one: such an installation can be updated.
    # Only with the two lines that installer wrote; any other file of that name is somebody's.
    assert "((Name = 'installation.txt') and EarlierNote(Folder + '\\' + Found.Name))" in ours
    assert "(GetArrayLength(Lines) = 2) and (Lines[0] = '{#AppId}')" in script
    # The test tries a copy of recordings, settings alone, something of somebody else
    # beside something of the installer, and a file in the folder of the program itself.
    test = (PACKAGING / "Test-Installer.ps1").read_text(encoding="ascii")
    for tried in ("'recordings\\call.wav'", "(Join-Path $GoneProgram 'config.toml')",
                  "'backup\\recordings\\call.wav'", "(Join-Path $Program 'my settings.toml')"):
        assert tried in test, tried


def test_a_first_installation_that_failed_leaves_a_way_to_clear_up() -> None:
    script = (PACKAGING / "installer.iss").read_text(encoding="ascii")
    take_back = script.split("function TakeBack(): Boolean;")[1].split("\nprocedure ")[0]
    # The line in the Windows app list goes last, and only when the folder is gone:
    # with it the next run of the installer is let into the folder.
    assert take_back.index("if DirExists(ExpandConstant('{app}')) then") < take_back.index(
        "RegDeleteKeyIncludingSubkeys(HKA, UninstallKey);")
    # The removal has two files and works only with both: both go, or both stay.
    assert take_back.index("CanGo(ExpandConstant('{app}\\unins000.exe')) and CanGo(") < take_back.index(
        "DeleteFile(ExpandConstant('{app}\\unins000.exe'));")
    assert "LeftOver := not TakeBack();" in script


def test_what_the_installer_opens_again_writes_nothing() -> None:
    script = (PACKAGING / "installer.iss").read_text(encoding="ascii")
    # The program was open, the update did not happen: it is opened again, and after
    # that the program folder and the speech parts are as they were, byte for byte.
    assert "'-B -m local_call_assistant.desktop'" in script
    # The Python of the installation reads no settings from outside, so the test passes
    # -B itself wherever it starts that Python.
    test = (PACKAGING / "Test-Installer.ps1").read_text(encoding="ascii")
    assert "PYTHONDONTWRITEBYTECODE" not in test
    for line in test.splitlines():
        if ("Invoke-Checked $Python" in line or "& $Python" in line
                or "-FilePath $Python" in line):
            assert "'-B'" in line or "$Python -B " in line, line


def test_the_scripts_have_no_two_names_that_differ_only_in_capitals() -> None:
    # PowerShell takes $Before and $before for the same variable: one would overwrite
    # the other without a word.
    for name in ("Test-Installer.ps1", "Build-Installer.ps1", "Show-Installer.ps1"):
        text = (PACKAGING / name).read_text(encoding="ascii")
        spellings: dict[str, set[str]] = {}
        for found in re.findall(r"\$([A-Za-z_][A-Za-z0-9_]*)", text):
            spellings.setdefault(found.lower(), set()).add(found)
        twice = sorted(sorted(names) for names in spellings.values() if len(names) > 1)
        assert not twice, f"{name}: {twice}"


def test_the_pictures_of_the_installer_are_taken_on_github_only() -> None:
    # Show-Installer.ps1 installs and removes the program and presses keys.
    show = (PACKAGING / "Show-Installer.ps1").read_text(encoding="ascii")
    test = (PACKAGING / "Test-Installer.ps1").read_text(encoding="ascii")
    for script in (show, test):
        # A machine that somebody set up for GitHub at home is not GitHub's machine.
        guard = "$env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted'"
        assert script.index(guard) < script.index("Start-Process")
        assert "foreach ($other in 'LCA_CONFIG', 'HF_HUB_CACHE')" in script
    assert "$env:LCA_HOME = Join-Path $env:RUNNER_TEMP" in show
    assert "$env:HF_HOME = Join-Path $env:RUNNER_TEMP" in show
    # A registry key is only made where there is none: making it again would empty it.
    made = [line for line in show.splitlines() if "New-Item -Path" in line]
    assert len(made) == 2 and all("if (-not (Test-Path -LiteralPath $" in line for line in made)
    workflow = (REPOSITORY / ".github" / "workflows" / "installer.yml").read_text(encoding="utf-8")
    pictures = workflow.split("- name: Pictures of the installer's pages")[1]
    # Only the two steps for the pictures may fail without the run failing. They come
    # after the checks and after the installer is kept, and have a time of their own.
    assert workflow.count("continue-on-error") == pictures.count("continue-on-error: true") == 2
    assert "timeout-minutes: 12" in pictures.split("- name:")[0]
    assert "timeout-minutes: 5" in pictures.split("- name: Keep the pictures")[1]
    assert (workflow.index("Test-Installer.ps1") < workflow.index("name: LocalCallAssistant-Setup")
            < workflow.index("Show-Installer.ps1"))


def test_the_check_of_a_new_version_needs_no_speech_parts() -> None:
    # An installation that has not downloaded its speech parts yet is not damaged.
    script = (PACKAGING / "installer.iss").read_text(encoding="ascii")
    found = re.search(r"'-B -c \"import ([a-z_., ]+)\"'", script)
    assert found
    code = (f"import sys; import {found.group(1)}; "
            "sys.exit(len({'numpy', 'av', 'faster_whisper', 'ctranslate2', 'sounddevice', "
            "'huggingface_hub', 'onnxruntime'} & set(sys.modules)))")
    assert subprocess.run([sys.executable, "-B", "-c", code], check=False).returncode == 0


def test_the_stand_in_for_the_open_program_uses_names_that_exist() -> None:
    # packaging/windows/trial_program.py only runs on GitHub's machine, with the
    # installed program. It reaches into these, so a new name is noticed here.
    source = (PACKAGING / "trial_program.py").read_text(encoding="ascii")
    compile(source, "trial_program.py", "exec")
    for owner, name in ((app_module, "system_backend"), (app_module, "_add_recorder"),
                        (app_module, "Desktop"), (app_module, "serve"),
                        (starter, "_sign_in"), (starter, "_post"), (starter, "_write_state"),
                        (starter, "_remove_own"), (starter, "STATE_FILE"),
                        (first_start.FirstStart, "here")):
        assert hasattr(owner, name) and f".{name}" in source, name


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.mark.skipif(os.name != "nt", reason="the stand-in runs with the installed program, on Windows")
def test_the_stand_in_for_the_open_program_gets_its_recording_running(tmp_path: Path) -> None:
    # The whole stand-in as Test-Installer.ps1 starts it, with a data folder and a port of
    # its own. The program refuses a start that does not name the state it answers, and
    # only GitHub's machine would have shown that: an update with a recording running.
    pytest.importorskip("numpy")
    pytest.importorskip("av")
    (tmp_path / "config.toml").write_text(f"[page]\nport = {_free_port()}\n", encoding="utf-8")
    says = tmp_path / "says.txt"
    env = {**os.environ, "LCA_HOME": str(tmp_path), "PYTHONPATH": str(REPOSITORY / "src")}
    env.pop(CONFIG_ENV, None)
    child = subprocess.Popen(
        [sys.executable, "-B", str(PACKAGING / "trial_program.py"), str(says)], env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        said, deadline = "", time.monotonic() + STAND_IN_SECONDS
        while time.monotonic() < deadline and not said.startswith(("recording", "failed")):
            time.sleep(0.2)
            said = says.read_text(encoding="utf-8") if says.exists() else ""
        assert said.startswith("recording"), said or "the stand-in said nothing"
    finally:
        child.kill()
        child.wait(10)

def test_the_installer_pages_follow_the_shared_guide() -> None:
    script = (PACKAGING / "installer.iss").read_text(encoding="ascii")
    # The summary is read without scrolling sideways.
    assert "WizardSizePercent=130,150" in script
    assert "WizardForm.ReadyMemo.WordWrap := True;" in script
    # A message has the name of the program, not "Setup" or "Uninstall".
    assert "SetupAppTitle={#AppName}" in script and "UninstallAppTitle={#AppName}" in script
    # Buttons say what they do.
    assert "['Open the folder', 'Leave it there']" in script
    assert "Open the folder with your recordings now?" not in script
    pictures = (PACKAGING / "Show-Installer.ps1").read_text(encoding="ascii")
    assert "$MessageTitle = $Bundle.Name" in pictures
    # The summary names everything the first start can download, the graphics card parts too.
    build = (PACKAGING / "Build-Installer.ps1").read_text(encoding="ascii")
    assert '"/DGpuMegabytes=$($Parts.Gpu.Megabytes)"' in build and "{#GpuMegabytes} MB more" in script
    # An update that did not work says on its last page what to do, not only in a message.
    assert "To try again, start this installer again." in script


def test_interactive_update_from_before_beta_9_leaves_opening_to_the_last_page():
    script = (PACKAGING / "installer.iss").read_text(encoding="ascii")
    change = script.split("procedure CurStepChanged")[1].split("procedure CurPageChanged")[0]
    success = change.split("if ChangeOver() then")[1].split("ExitCode := NotCompleted")[0]
    assert "WasOpen and (not HadWindow) and (not WizardSilent)" in success
    assert "StrToVersion(OldVersion, Previous)" in success
    assert "StrToVersion('0.2.0.39', FirstWithWindow)" in success
    assert "ComparePackedVersion(Previous, FirstWithWindow) < 0" in success
    assert success.index("CheckOpenNow := True") < success.index("WasOpen := False")
    assert "if (CurPageID = wpFinished) and CheckOpenNow" in script
    assert "WizardForm.RunList.Checked[0] := True" in script
    assert "postinstall nowait skipifsilent unchecked; Check: MayOpenNow" in script


@pytest.mark.parametrize("file", ["packaging/windows/installer.iss", "launcher/windows/Setup-Window.ps1"])
def test_setup_explains_the_program_before_the_window(file):
    text = (REPOSITORY / file).read_text(encoding="ascii")
    assert ("turns a call into a transcript on this computer, and into a short summary if you want one. "
            "The app opens in a window of its own only when you ask it to, "
            "and asks before it ever uses your browser.") in text
