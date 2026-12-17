# Freefall Focus for macOS

A fork of [Freefall 0.3.0](https://github.com/walidboulanouar/freefall/tree/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a) for Apple silicon Macs running macOS 14 or later. Focus keeps the Swift menu bar app, Python model service, voice controls, and desktop automation. It adds a one-window text finder, a persistent assistant pause, and a safer starting mode.

![Local text search with the first of two revenue matches selected](assets/focus.png)

## Build and open

On a fresh Mac, install Apple's Command Line Tools with `xcode-select --install` if needed. Wait for installation to finish. Check `swift --version` for Swift 6 or newer. Install [uv](https://docs.astral.sh/uv/) with `brew install uv` if you use Homebrew. Python 3.12 or 3.13 supports the optional on-device speech packages.

```sh
git clone https://github.com/AbhiByte/freefall.git
cd freefall
uv venv --python 3.12 .venv
make app-adhoc
make focus-check
make open
```

Run the last three commands from an existing checkout after pulling updates. Quit any running copy first. The source build uses this checkout's virtual environment. If you move the checkout, run `make app-adhoc` again. The app starts the Python service on its own.

For a standalone copy, run `make dmg && make dmg-check` on the build Mac. It builds, mounts, verifies and exercises `dist/Freefall.dmg`. Open the image and copy the app to Applications. The filename is still `Freefall.app`. If you have upstream Freefall installed, keep both by naming the new copy `Freefall Focus.app` in a separate folder before moving it into Applications. Run one copy at a time. The disk image includes Python. It is locally signed by default and has no Apple notarization, so a downloaded copy can be blocked on another Mac. Build from source there.

## Try it without an account

1. On first launch, the menu bar says **Paused**. The first window shows a generated sample report. On later launches, use **Find text** in the menu bar popover or right-click the icon and choose **Find Text in Window**.
2. Search for `revenue`. Expect two matching lines. Select **Q3 revenue** and check that the orange outline moves to the second row. Use **Copy selected line** and paste into a blank TextEdit document. OCR can make mistakes, so check numbers against the preview.
3. In TextEdit, type `Blue bicycle 4827` into an otherwise empty document. Click **Choose window** in Focus, select just that window in the macOS picker, and search for `bicycle`. Edit the original. The preview stays unchanged until you pick the window again.
4. Click **Clear**. The preview, search and matches disappear. Close the window, quit Focus from the menu bar, then open it again. The assistant stays paused.

The sample requires no screen, microphone or input permissions. The window picker authorizes a single snapshot. Vision reads it locally. The finder does not write snapshots to files or submit them to the assistant. Clearing, closing or continuing discards the finder's results. Text you explicitly copy stays on the system clipboard and can be visible to other apps or clipboard sync.

## Set up the assistant

1. With the source build, run `open app/build/FixtureApp.app`. This local practice window contains a search field and a button. For a disk-image-only install, use a blank TextEdit document instead.
2. Choose **Set up assistant**. For a scripted trial use **Demo** or **See it work first**. The built-in trial does not require an API key. For general instructions, choose a supported model during setup or under **Settings → Models**. Check the selected provider, especially if an agent CLI is already signed in. Hosted providers may charge for requests.
3. On the sharing page, choose **Private mode: one app** and select FixtureApp. You can change this in **Settings → Privacy**. Read the recipient list before accepting. A live assistant session can stream visible content to the selected service even in Dry Run. Private mode covers the chosen app's windows. Close sensitive documents in that app first.
4. In **System Settings → Privacy & Security**, grant access to the Focus app as needed. Screen & System Audio Recording enables assistant screen capture. Accessibility enables UI inspection and control. Microphone is for voice. Input Monitoring enables the input tap for Drive. Follow any quit-and-reopen prompt. A menu label may say Freefall. Choose the copy you built.
5. Keep **Dry run** selected and confirmations enabled. For voice, check **Settings → Voice** and **Settings → Shortcuts**. Hold the displayed talk shortcut while speaking, then release. Leave Live off until you intend to stream microphone audio.

## Test with a model

Use a configured model with vision for these tests. Demo is scripted. Leave other apps closed and watch the practice window.

| Mode or control | What to try | Expected result |
| --- | --- | --- |
| Dry run | Ask “In FixtureApp, search for cobalt.” | A plan appears. The field stays empty and the label stays “No search yet”. |
| Guide | Ask “Point to the Search button.” | The assistant can point or explain. It cannot type or click. |
| Background | Repeat the cobalt request. | The field should read “cobalt” and the label should become “Results for cobalt”. Your pointer stays put. |
| Pause | Select **Pause** in the popover, then press the talk shortcut. | The assistant disconnects and the microphone stays off. **Resume assistant** starts a new session. Old queued requests are discarded. |
| Drive, optional | In **Settings → Safety**, enable **Allow Drive mode**. Switch to Drive and request another practice search. Press Escape twice while it is working. | The session stops and the menu bar shows **Paused**. Keyboard or pointer takeover detected during active Drive work also pauses the assistant. Resume explicitly. |

**Drive controls the real keyboard and mouse.** Test only in disposable windows. Keep confirmations on. Use Escape twice to stop. Use **Pause** to disconnect in any mode. Pausing stops future session capture and audio. It cannot recall data already sent or reverse completed actions. The local service may stay running until you quit.

## Automated checks and troubleshooting

- `make focus-check` verifies the local signature and runs the packaged executable in isolated demo settings. Expect `"ok": true`, `"disclosure_gate_held": true`, `"privacy_paused": true` and `"revenue_matches": 2`. The printed output directory contains `result.json`, `brain.log` and offscreen renders. This check sends no real screen, voice or input.
- `make test-swift` runs the native suite. `make test-python` installs the development dependencies and runs the Python suite. `make demo` runs a scripted CLI example. `make doctor` reports saved configuration and permissions. Look for the app's own permissions separately from Terminal's.
- If a rebuild loses grants, remove the old entry in Privacy & Security and add the current app again. For frequent development, `make app` uses stable signing and may create a local signing identity in a dedicated keychain.
- If the menu bar icon is hidden, open the app again. If startup fails, inspect `~/Library/Logs/Freefall Focus/brain.log`. Settings and Keychain use `com.abhibyte.freefall.focus`. App history and source installation paths live under `~/Library/Application Support/Freefall Focus/`. The default model-service data and companion memory directory is `~/.freefall-focus/`. The upstream CLI control socket, action lock and model downloads may use shared locations.
- To update a source checkout, quit the app, run `git pull --ff-only`, then rebuild and repeat the checks. Focus disables the upstream binary updater. To uninstall, quit the app and remove the app copy. Remove saved provider keys via Settings before uninstalling if you no longer need them.

See the [original project guide](https://github.com/walidboulanouar/freefall/blob/8fc22dd0255aebf05d1aa777dd2920ebdcdd472a/README.md) for protocol, providers and CLI background. Upstream downloads contain the original app. Freefall and Focus are provided under the [MIT license](LICENSE).
