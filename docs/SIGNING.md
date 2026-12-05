# Signing KanjiLens.exe

Windows warns before opening an unsigned exe ("Windows protected your PC"). KanjiLens applies to the
[SignPath Foundation](https://signpath.org/), which signs open-source projects for free. Their certificate
is issued to SignPath Foundation and only signs what GitHub Actions built from this public repository.

A signature doesn't remove SmartScreen's warning at once. Microsoft gives a signed file its reputation as
people download it, but the warning names a verified publisher and goes away sooner.

## How a release is built

1. A release `vX.Y.Z` is published on GitHub.
2. `.github/workflows/release.yml` builds the exe on GitHub's Windows machine (`scripts/build-exe.ps1 -NoZip`).
3. With SignPath set up, the build goes to SignPath, which signs `KanjiLens.exe`. The workflow checks the
   signature.
4. The workflow zips the build and attaches `KanjiLens-X.Y.Z-windows.zip` to the release. GitHub publishes
   its SHA-256, and KanjiLens's updater checks the download against it.

Until SignPath is set up, step 3 is skipped and the zip is attached unsigned.

## Setting up SignPath (once)

1. Check that two-factor authentication is on for the GitHub account. SignPath Foundation requires it of
   everyone who can push.
2. Apply at <https://signpath.org/apply> with the repository's URL. Say that the exe is built with
   PyInstaller by `.github/workflows/release.yml`, and point to the "Code signing policy" below.
3. Once approved, on <https://app.signpath.io>:
   - Add the GitHub Actions *trusted build system* to the project.
   - Make the artifact configuration from `.signpath/artifact-configuration.xml`.
   - Note the organization ID, the project slug and the signing policy slug (usually `release-signing`).
   - Make an API token for a CI user that may submit to that policy.
4. In the repository's **Settings → Secrets and variables → Actions**, add:
   - **Secret** `SIGNPATH_API_TOKEN`: the token.
   - **Variable** `SIGNPATH_ORGANIZATION_ID`: the organization ID.
   - **Variable** `SIGNPATH_PROJECT_SLUG`: the project slug.
   - **Variable** `SIGNPATH_SIGNING_POLICY_SLUG`: the signing policy slug.

From then on, each published release is signed. SignPath may ask for each signing request to be approved
on app.signpath.io. The workflow waits up to an hour for that.

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by
[SignPath Foundation](https://signpath.org). (This line applies once SignPath Foundation has accepted the project.)

- Committers and reviewers: the members of the
  [mizuiroame/kanji-lens](https://github.com/mizuiroame/kanji-lens) repository.
- Approvers: the repository's owner.
- Only `KanjiLens.exe` from this repository is signed, built by GitHub Actions from a published release tag.

### Privacy

KanjiLens reads the screen on the computer it runs on and sends no text, image or word anywhere. It
connects to the network only for these:

- The first start downloads the dictionary, the JLPT lists and the models from their public sources
  (GitHub, the EDRDG, Argos Translate's argos-net.com).
- Once a day (at each start while a newer version isn't installed) it asks GitHub's public API whether there is a new version. This can be turned off in
  Settings.
- It downloads a new version from GitHub when the user chooses to install it.
- The websocket for texthookers listens on the local computer only, and only when it is turned on.
- Sending words to Anki talks to AnkiConnect on the local computer (127.0.0.1).
