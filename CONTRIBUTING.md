# Contributing

Bug reports, corrections and small fixes are welcome. For anything larger, please open an issue
first, so that you don't build something that doesn't fit.

**Never attach a real recording, transcript or note.** Use an invented one. Read a log before
you paste it: it can contain file names and folder names.

The most useful thing right now is a report about [recording on Windows](docs/recording.md):
your Windows version, the kind of headset, and whether the two checks in that guide passed.
[Help test it](README.md#help-test-it) has a ten-minute try with an invented call.

## Set up

```bash
git clone https://github.com/FriedrichHi/local-call-assistant.git
cd local-call-assistant
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[test]"
pytest
```

That takes one to two minutes and needs no speech model, sound device or account. Tests that need more
libraries are skipped. To run those too:

```bash
pip install -e ".[test,transcription,recording]"
pytest
```

On Linux one test then stays skipped (on Windows a few more): it loads the real name model (355 MB).
[tests/test_deidentify.py](tests/test_deidentify.py) says how to run it.

## What a change has to keep

- **Nothing without consent.** No recording, no processing, no exception and no setting for it.
- **Off by default.** Whatever sends data off the computer has to be switched on by the user.
- **If in doubt, stop.** When consent can't be read or the filter can't run, nothing is processed
  or sent.
- **The audio is never lost.** A failure in a later step leaves the recording as it was.
- A bug fix comes with a test that fails without it.
- Texts for the user are in plain words, and say what to do next.

[Architecture](docs/architecture.md) explains how the parts fit together and why.

By contributing you agree that your work is published under the [MIT licence](LICENSE).
