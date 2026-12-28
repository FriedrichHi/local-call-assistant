# Files for app stores and package sites

Nothing here has been submitted anywhere, and there is no release yet.

| Folder or file | For | Before it can be used |
|---|---|---|
| `winget/` | Windows' own `winget install` | a release with the installer; its address and checksum in the installer file; `winget validate` and a test in Windows Sandbox |
| `../.github/workflows/publish-pypi.yml` | the Python package site, for `uv tool install "local-call-assistant[transcription]"` on Linux | an account there that trusts this workflow, and a version tag. Started by hand |
| `store-texts.md` | descriptions, keywords and the answers stores ask for | reading them again when the program changes |

## Before anything is published for the first time

1. In the repository's settings, create the environment `pypi`: only tags that match `v*`, and one person has to approve. Without this, GitHub makes the environment by itself, with no protection.
2. A rule for tags `v*`: only the owner can create them, nobody can move or delete them. Tag only a commit on `main` that was reviewed. The workflow can also be started through GitHub's interface for programs, so these two rules are what protects it.
3. On PyPI, name exactly this repository, `publish-pypi.yml` and `pypi` as the publisher.

## Before the entry goes to winget

- The [rules for winget](https://learn.microsoft.com/en-us/windows/package-manager/package/windows-package-manager-policies) (1.5.2 to 1.5.5) ask for four things: the user's own yes before personal information goes to an outside service, written consent that can be withdrawn when it is about somebody else, modern encryption where it is stored or sent, and a yes and a reason for very sensitive information such as health or money, which a call can contain. The box for a summary starts empty, and Ask and Web in live help need a yes in each call. But files aren't encrypted by the program, and the consent of the others is only what the user says about it. Decide how the program meets these rules first. The Microsoft Store has the same ones (10.5.2 to 10.5.5).
- Winget compares versions partly as text. For Windows the version is to become four plain numbers: `0.1.0` is `0.1.0.100`, which leaves room for test versions before it. The installer has to report the same number.
- The texts describe the version with the installer: a first start that downloads the speech recognition after a yes. That version isn't released yet.

The product code in the winget file is reserved for the planned installer: its `AppId` with `_is1` behind it, as Inno Setup registers it. After that it never changes, because Windows recognizes the program by it. Compare it with what the real installer registers.

**The planned installer must not contain PyAV.** Its Windows package has the video encoders x264 and x265 inside, which are under the GPL (looked into `av-18.1.1-cp311-abi3-win_amd64.whl` on 26 December 2026: `libx264-165` and `libx265` are in `av.libs`). It is to be downloaded on the user's computer instead. The NVIDIA library is not open source and never goes in either. See [licences](../docs/third-party.md).

The format was checked on 26 December 2026 against the schemas of winget 1.28.
