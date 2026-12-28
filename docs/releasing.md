# Release the installed Windows program

The program trusts the maintainer's Ed25519 signature. A token that can write
drafts could also publish. The workflow alone cannot protect users. The
signature covers the exact release description, including the installer's size
and SHA-256. GitHub could hide a newer release. Settings shows the last check.

Authenticode is separate and still missing. Windows may warn people when they
start the installer. Even Authenticode would not guarantee that the warning goes away.

## Once

1. On a trusted computer, install Python 3.11 or later with OpenSSL 3, the
   OpenSSL 3 command line, Git and a current GitHub CLI. Check that
   `gh attestation verify --help` lists the source and signer options used in
   `packaging/release/sign_update.py`. Sign in with `gh auth login`.
2. Review and copy `packaging/release/sign_update.py` and
   `src/local_call_assistant/desktop/update_manifest.py` together into a protected
   folder outside the release checkout. Run the commands below from that folder.
   Keep the tools there. Review changes separately before replacing either copy.
   The script pins the SHA-256 of `.github/workflows/release.yml`. A changed
   workflow requires a separate review and a new pin.
3. Run `python -I sign_update.py make-key signing.pem`. Enter a strong passphrase
   at OpenSSL's prompts. Put only the printed **public** hex digits between the
   quotes in `PUBLIC_KEY = bytes.fromhex("")` in both copies of
   `update_manifest.py`. Review the change before building. Until a key is
   installed, the program makes no update requests.
4. The maintainer keeps one private key and one protected copy of it. Keep the
   backup separately, offline. Keep the key and passphrase out of Git, GitHub,
   Actions and command lines. A new key comes through a release signed by the
   old one. Keep the trusted verifier on the old key until that release is signed.
   After a theft, people install a new version by hand.
5. Turn on immutable releases in the repository settings. Protect tags matching
   `v*` with a ruleset. Only release maintainers may create them. Block changes
   and deletion. Never reuse a version or move a tag.

## Each release

1. Set the same stable version in `pyproject.toml` and
   `src/local_call_assistant/version.py`, for example `0.3.0`. Review the changes
   and record the full 40-digit commit from that review. Keep the previous
   signed commit and update files in your release records.
2. In the reviewed checkout, tag that commit with `git tag v0.3.0 COMMIT` and
   push just that tag with `git push origin refs/tags/v0.3.0`. Replace the
   example version and COMMIT throughout.
3. Run `gh workflow run release.yml --ref v0.3.0` in that checkout. Check that
   the run built, tested and attested the installer. Download
   `LocalCallAssistant-0.3.0-Setup.exe` from the draft into an empty folder
   outside the checkout.
4. From the protected tools folder, run the command below. Replace PREVIOUS
   with the last signed commit, or `first` for the very first release.
   Give one to three short lines with separate `--change` options.

   ```text
   python -I sign_update.py sign ../draft/LocalCallAssistant-0.3.0-Setup.exe --repo ../checkout --key signing.pem --previous PREVIOUS --change "You can change microphones during a call."
   ```

5. Type the reviewed commit from your records. Never take it from GitHub.
   Check the attestation, change summary, version, package sizes and release
   lines. Inspect any unexpected change in the reviewed checkout. Only then type
   `sign 0.3.0` and enter the passphrase at OpenSSL's prompt. The tool verifies
   its signature using the program's verifier.
6. Upload `update.json` and `update.json.sig` beside the installer in the same
   draft. Keep the exact bytes. Check that the installer still has the SHA-256
   you signed. Publish the three assets as the latest stable release.
