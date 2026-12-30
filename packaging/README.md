# Files for app stores and package sites

Nothing here has been submitted anywhere, and there is no release yet.

**The texts assume the open drafts 24 to 37**, read at commit `10eae26` (0.2.0 beta 7) on 30 December 2026. That means `PRIVACY.md`, `store-texts.md` and the description for winget. They also assume a fix on top of them (branch `fix/call-start-destinations`): after a yes in the small call-start window, the second computer and the notes folder wait for a yes on the recording's page. The texts don't fit `main` before all of this is merged, so this branch goes in after it. If one of them changes or stays out, read the texts again.

| Folder or file | For | Before it can be used |
|---|---|---|
| `winget/` | Windows' own `winget install` | a published release with the installer; every line marked `FILL IN FROM THE RELEASE`; `winget validate` and a test in Windows Sandbox |
| `../.github/workflows/publish-pypi.yml` | the Python package site, for `uv tool install "local-call-assistant[transcription]"` on Linux | an account there that trusts this workflow, and a version tag. Started by hand |
| `store-texts.md` | descriptions, keywords and the answers stores ask for | reading them again when the program changes |

## Before anything is published for the first time

1. In the repository's settings, create the environment `pypi`: only tags that match `v*`, and one person has to approve. Without this, GitHub makes the environment by itself, with no protection.
2. A rule for tags `v*`: only the owner can create them, nobody can move or delete them. Tag only a commit on `main` that was reviewed. The workflow can also be started through GitHub's interface for programs, so these two rules are what protects it.
3. On PyPI, name exactly this repository, `publish-pypi.yml` and `pypi` as the publisher.

## Before the entry goes to winget

- **Fill in from the release.** Which version comes out first isn't decided. `0.2.0` in the three files is a placeholder. `release.yml` from draft 26 only makes a draft release. After it is published, download the installer from its public address and take the checksum from that file, never from an earlier build. The steps for a release are in `docs/releasing.md` of that draft.
- **To decide before submitting: rules 1.5.2 to 1.5.5** of the [rules for winget](https://learn.microsoft.com/en-us/windows/package-manager/package/windows-package-manager-policies), read on 30 December 2026. The Microsoft Store has the same ones (10.5.2 to 10.5.5).
  - 1.5.2, the user's own yes before personal information goes out, and a way to take it back: the box for a summary starts empty, Ask and Web need a yes in each call, and both can be taken back.
  - 1.5.3, *written* consent from other people whose information goes out or is shown to the user, which they can withdraw: **not met as written.** The program only records what the user says about the others.
  - 1.5.4, storing and sending "by using modern cryptography methods": **not met as written.** Recordings, transcripts and notes are plain files. The texts say so and advise disk encryption.
  - 1.5.5, very sensitive information such as health or money only if the program's purpose needs it, with a yes and a clear explanation: open. A call can contain it. The program asks before each recording, but not about this in particular.
  - **Recommendation:** publish on GitHub first. Then ask the people who run winget, before submitting, how these rules apply to a recorder that keeps plain files on the user's own computer and asks only its user for consent. Name the gaps in 1.5.3 and 1.5.4 and the open point in 1.5.5. Submit only after a yes. Don't build encryption just for this, because a lost key would mean lost recordings.
- Winget compares versions partly as text. So the installer reports four plain numbers: `0.2.0` is `0.2.0.100`, and beta 7 before it is `0.2.0.37`. The entry needs the same number.
- The texts describe the version with the installer: a first start that downloads the speech recognition after a yes. That version isn't released yet.

The product code in the winget file is the installer's `AppId` with `_is1` behind it, as Inno Setup registers it. It never changes, because Windows recognizes the program by it.

**The installer must not contain PyAV.** Its Windows package has the video encoders x264 and x265 inside, which are under the GPL (looked into `av-18.1.1-cp311-abi3-win_amd64.whl` on 26 December 2026: `libx264-165` and `libx265` are in `av.libs`). The first start downloads it on the user's computer instead. The NVIDIA library is not open source and never goes in either. See [licences](../docs/third-party.md).

The format was checked on 26 December 2026 against the schemas of winget 1.28.
