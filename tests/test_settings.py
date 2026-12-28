"""Changing settings from the page: the file stays the user's, and never ends up broken."""

import tomllib
from pathlib import Path

import pytest
from conftest import install_model

from local_call_assistant import settings
from local_call_assistant.config import load_config
from local_call_assistant.settings import Change, SettingsError

OWN_FILE = """# my settings
max_attempts = 5

[transcription]
enabled = false        # switched off for now
model = "small"  # tiny, base, small # and more

[obsidian]
inbox = "C:/vault/Inbox"

[page]
port = 9000
"""


def test_a_change_touches_only_its_own_line() -> None:
    after = settings.apply(OWN_FILE, [Change("transcription", "enabled", True),
                                      Change("transcription", "model", "large-v3"),
                                      Change("transcription", "language", "de")])
    assert after == OWN_FILE.replace(
        "enabled = false        # switched off for now", "enabled = true  # switched off for now"
    ).replace('model = "small"  # tiny', 'model = "large-v3"  # tiny'
              ).replace("\n\n[obsidian]", '\nlanguage = "de"\n\n[obsidian]')
    assert tomllib.loads(after)["page"] == {"port": 9000}


def test_a_setting_can_be_taken_out_and_a_section_added() -> None:
    after = settings.apply(OWN_FILE, [Change("obsidian", "inbox", None),
                                      Change("claude", "enabled", True),
                                      Change("transcription", "language", None)])
    data = tomllib.loads(after)
    assert data["obsidian"] == {} and data["claude"] == {"enabled": True}
    assert after.endswith("port = 9000\n\n[claude]\nenabled = true\n")


def test_windows_line_ends_stay() -> None:
    after = settings.apply("[transcription]\r\nenabled = false\r\n",
                           [Change("transcription", "enabled", True)])
    assert after == "[transcription]\r\nenabled = true\r\n"


@pytest.mark.parametrize("text", [
    'x = "a # b"  # c', "x = 'a # b' # c", 'x = "a \\" # b"   # c', "x = 1 # c", "x=true# c"])
def test_only_a_real_comment_is_kept(text: str) -> None:
    after = settings.apply(f"[s]\n{text}\n", [Change("s", "x", "new")])
    assert after.split("\n")[1] == 'x = "new"  ' + text[text.rindex("# c"):]


def test_text_is_written_so_that_it_reads_back_the_same() -> None:
    awkward = 'C:\\Users\\Zoë "Z"\\Notes\ttab'
    after = settings.apply("", [Change("obsidian", "inbox", awkward)])
    assert tomllib.loads(after)["obsidian"]["inbox"] == awkward


@pytest.mark.parametrize("text", [
    '[transcription]\nmodel = """\nsmall"""\n',          # a value over several lines
    'transcription = { model = "small" }\n',             # the section written on one line
    'transcription.model = "small"\n',                   # ... or with dots
    '[transcription]\nmodel = "small"\nmodel = "tiny"\n',  # a file that does not load at all
])
def test_what_it_cannot_change_safely_it_leaves_alone(tmp_path: Path, text: str) -> None:
    (tmp_path / "config.toml").write_text(text, encoding="utf-8")
    with pytest.raises(SettingsError):
        settings.save(tmp_path, [Change("transcription", "model", "large-v3")])
    assert (tmp_path / "config.toml").read_text(encoding="utf-8") == text


def test_settings_that_do_not_fit_together_are_not_written(tmp_path: Path) -> None:
    text = ('[transcription]\nenabled = true\n[homeserver]\nenabled = true\nhost = "h"\n'
            'remote_command = "/opt/lca"\n[hermes]\nenabled = true\n')
    (tmp_path / "config.toml").write_text(text, encoding="utf-8")
    for change in (Change("transcription", "enabled", False), Change("claude", "enabled", True)):
        with pytest.raises(SettingsError, match="do not fit together"):
            settings.save(tmp_path, [change])
    assert (tmp_path / "config.toml").read_text(encoding="utf-8") == text


def test_the_first_save_makes_a_file_the_program_loads(tmp_path: Path) -> None:
    root = tmp_path / "not there yet"
    config = settings.save(root, [Change("transcription", "enabled", True),
                                  Change("transcription", "model", "medium")])
    assert config == load_config(root)
    assert (config.transcription.enabled, config.transcription.model) == (True, "medium")
    assert (root / "config.toml").read_text(encoding="utf-8").startswith("# Settings of")


def test_the_page_can_only_ask_for_what_it_shows(tmp_path: Path) -> None:
    install_model("medium", 1_527_906_378)
    current = load_config(tmp_path)
    same = settings.describe(current)["values"]
    assert settings.changes_from(same, current) == []
    assert settings.changes_from({"model": " medium ", "language": "de", "summaries": True,
                                  "inbox": str(tmp_path)}, current) == [
        Change("transcription", "model", "medium"), Change("transcription", "language", "de"),
        Change("claude", "enabled", True), Change("obsidian", "inbox", str(tmp_path))]
    for refused in ({"port": 9000}, {"model": "../x"}, {"model": 5}, {"language": "german"},
                    {"device": "gpu"}, {"transcription": "yes"}, {"inbox": "relative/folder"},
                    {"inbox": str(tmp_path / "missing")}):
        with pytest.raises(SettingsError):
            settings.changes_from(refused, current)


def test_an_empty_language_and_folder_take_the_setting_out(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        f'[transcription]\nlanguage = "de"\n[obsidian]\ninbox = {str(tmp_path)!r}\n', encoding="utf-8")
    current = load_config(tmp_path)
    changes = settings.changes_from({"language": "", "inbox": ""}, current)
    assert changes == [Change("transcription", "language", None), Change("obsidian", "inbox", None)]
    after = settings.save(tmp_path, changes)
    assert after.transcription.language is None and after.obsidian.inbox is None


def test_it_knows_which_speech_models_are_on_this_computer(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    snapshot = tmp_path / "models--Systran--faster-whisper-small" / "snapshots" / "abc"
    snapshot.mkdir(parents=True)
    assert not settings.model_is_here("small")  # a download that only began
    (snapshot / "model.bin").write_bytes(b"x")
    assert not settings.model_is_here("small")
    install_model("small", 483_546_902)
    here = {m["name"]: m["here"] for m in settings.describe(load_config(tmp_path))["models"]}
    assert here == {"tiny": False, "base": False, "small": True, "medium": False, "large-v3": False}
    monkeypatch.delenv("HF_HUB_CACHE")
    monkeypatch.setenv("HF_HOME", str(tmp_path / "home"))
    assert settings.model_folder("tiny") == (
        tmp_path / "home" / "hub" / "models--Systran--faster-whisper-tiny")


def test_live_text_and_final_text_are_independent(tmp_path):
    (tmp_path / "config.toml").write_text("[live]\nenabled = true\n")
    shown = settings.describe(load_config(tmp_path))
    assert not shown["values"]["transcription"] and shown["values"]["live"]
    for section in ["[live]", "[live_help]"]:
        assert any(section in line for line in shown["only_in_file"])


def test_the_live_switches_are_off_until_asked_for_and_leave_the_rest_alone(tmp_path):
    before = load_config(tmp_path)
    assert settings.DEFAULTS["live"] is settings.DEFAULTS["live_help"] is False
    assert not before.live.enabled and not before.live_help.enabled
    text = ('# mine\n[live]\nmodel = "tiny"  # quick\n\n[live_help]\nenabled = false # not yet\n'
            'card_model = "haiku"\n[live_help.plane_projects]\n')
    (tmp_path / "config.toml").write_text(text, encoding="utf-8")
    for name in ("live", "live_help"):
        for wrong in ("true", 1, None):
            with pytest.raises(settings.SettingsError):
                settings.changes_from({name: wrong}, before)
    one = settings.save(tmp_path, settings.changes_from({"live": True}, load_config(tmp_path)))
    assert one.live.enabled and not one.live_help.enabled  # one switch never moves the other
    both = settings.save(tmp_path, settings.changes_from({"live_help": True}, one))
    assert both.live.enabled and both.live.model == "tiny" and not both.claude.enabled
    assert both.live_help.enabled and both.live_help.card_model == "haiku"
    after = (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert "# mine" in after and "# quick" in after and "enabled = true  # not yet" in after


def test_settings_say_what_live_help_still_needs_without_naming_a_client(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "models"))
    shown = settings.describe(load_config(tmp_path))
    assert shown["live_model"] == {"name": "small", "megabytes": 464, "here": False}
    assert shown["live_help_file"] == {"state": "missing", "usual_place": True}
    rule = tmp_path / "live-help.toml"
    rule.write_text("[[clients]]\nid = 'nordwind'\n", encoding="utf-8")  # no names: not usable
    assert settings.describe(load_config(tmp_path))["live_help_file"]["state"] == "unusable"
    rule.write_text("[[sources]]\nid = 'a'\nkind = 'folder'\nclient = ['mine']\n", encoding="utf-8")
    assert settings.describe(load_config(tmp_path))["live_help_file"]["state"] == "unusable"
    rule.write_text("[[clients]]\nid = 'nordwind'\nnames = ['Nordwind']\n", encoding="utf-8")
    assert settings.describe(load_config(tmp_path))["live_help_file"]["state"] == "ready"
    (tmp_path / "config.toml").write_text('[live_help]\nrule_file = "a\\u0000b"\n', encoding="utf-8")
    odd = load_config(tmp_path)  # no path at all: Settings opens and saves all the same
    assert settings.describe(odd)["live_help_file"]["state"] == "unusable"
    assert settings.changes_from({"language": "de"}, odd)
    elsewhere = tmp_path / "Nordwind rules.toml"
    rule.rename(elsewhere)
    (tmp_path / "config.toml").write_text(
        f"[live]\nmodel = 'my-own'\n[live_help]\nrule_file = '{elsewhere}'\n", encoding="utf-8")
    shown = settings.describe(load_config(tmp_path))
    assert shown["live_help_file"] == {"state": "ready", "usual_place": False}
    assert "nordwind" not in str(shown).casefold()
    assert shown["live_model"]["megabytes"] is None


def test_documented_rule_file_uses_the_application_folder():
    from local_call_assistant.config import APP_DIR_NAME
    doc = (Path(__file__).parents[1] / "docs/live-help-package.md").read_text(encoding="utf-8")
    assert f"Local/{APP_DIR_NAME}/live-help.toml" in doc


def test_one_complete_snapshot_in_the_right_repository(monkeypatch):
    name = "large-v3-turbo"
    minimum = (1_617_884_929 * 95 + 99) // 100
    folder = install_model(name, minimum)
    assert folder.parents[1].name == "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo"
    wrong = settings.model_cache() / "models--Systran--faster-whisper-large-v3-turbo"
    folder.parents[1].rename(wrong)
    assert not settings.model_is_here(name)
    other = folder.parent / "other"
    other.mkdir(parents=True)
    folder = install_model(name, minimum - 1)
    assert not settings.model_is_here(name)
    install_model(name, minimum)
    assert settings.model_is_here(name)
    (folder / "vocabulary.txt").rename(folder / "vocabulary.json")
    assert settings.model_is_here(name)
    for file in ("vocabulary.json", "tokenizer.json", "config.json", "model.bin"):
        (folder / file).rename(other / file)
        assert not settings.model_is_here(name)
        (other / file).rename(folder / file)
    (folder / "config.json").write_bytes(b"")
    assert not settings.model_is_here(name)
    install_model(name, minimum)
    monkeypatch.setattr(Path, "iterdir", lambda self: (_ for _ in ()).throw(PermissionError()))
    assert not settings.model_is_here(name)


def test_broken_weight_link_is_not_installed():
    folder = install_model("tiny")
    weights = folder / "model.bin"
    weights.unlink()
    try:
        weights.symlink_to(folder / "missing")
    except OSError:
        pytest.skip("Cannot make links on this computer")
    assert not settings.model_is_here("tiny")


def test_only_installed_extras_are_offered(tmp_path):
    install_model("tiny.en")
    install_model("large-v3-turbo", 1_617_884_929)
    models = settings.describe(load_config(tmp_path))["models"]
    assert [m["name"] for m in models] == ["tiny.en", "large-v3-turbo"] + [m.name for m in settings.MODELS]
    assert "English only" in models[0]["about"]
    assert "Not recommended" in models[1]["about"]
    assert "repeated whole sentences" in models[1]["about"]


def test_a_missing_model_cannot_be_chosen_locally(tmp_path):
    now = load_config(tmp_path)
    for model in ("tiny", "tiny.en", "custom"):
        with pytest.raises(SettingsError, match="installed"):
            settings.changes_from({"model": model}, now)
    assert not settings.changes_from({"model": "small"}, now)
    install_model("tiny.en")
    assert settings.changes_from({"model": "tiny.en"}, now)
    file = tmp_path / "config.toml"
    file.write_text('[transcription]\nmodel = "custom"\n')
    assert not settings.changes_from({"model": "custom"}, load_config(tmp_path))
    file.write_text('[transcription]\nenabled = true\n[homeserver]\nenabled = true\n'
                    'host = "example"\nremote_command = "/opt/lca"\n')
    assert settings.changes_from({"model": "medium"}, load_config(tmp_path))
