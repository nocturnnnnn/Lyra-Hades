# Lyra & Hades

A personal voice assistant for Arch Linux and Hyprland, built on [Mark-LVIII](https://github.com/FatihMakes/Mark-LVIII) by **FatihMakes**.

**Original work © 2026 FatihMakes.** This noncommercial fork by [nocturnnnnn](https://github.com/nocturnnnnn) retains the [Creative Commons Attribution–NonCommercial 4.0 license](LICENSE). The fork adapts the original dashboard and adds two personalities, revised voice handling and local controls.

## One dashboard, two voices

| | Lyra | Hades |
|---|---|---|
| Style | Warm, conversational | Calm, analytical |
| Best for | Everyday questions and conversation | Research discussion and technical explanations |
| Default Live voice | Aoede | Charon |
| HUD | Moonlight blue | Crimson |

Click the name in the upper-left corner to switch. Changing personalities ends an active call. Each personality remembers its own playback volume, starting at 55%.

In **Setup → Customise Assistant**, select a preset under either name and press **Preview**. The sample plays at that personality’s volume. Use **Stop** or **Esc** to interrupt it. Changing the selection stops the clip and leaves your saved voice alone until you choose **Apply Changes**.

Preview fetches a short public recording from Google AI Studio (`www.gstatic.com`) on demand. It needs internet for uncached voices, uses no API key or Gemini quota, and keeps up to eight clips in RAM. No microphone, conversation, or profile data is sent. End Live or wake listening before previewing.

Press **F4** to hear your saved choice in a call. The [Live presets](https://docs.cloud.google.com/gemini/platform/models/live-api/configure-language-voice) can sound different in conversation. Hades requests a calm British delivery in English.

Both assistants can use “sir” occasionally. Turn this off in the same panel to skip the title. Gemini receives a style instruction with your chat or call. This setting does not send your local name or profile.

## Start a conversation

The current alpha targets a configured Linux desktop with Python, PyQt6, PipeWire and a desktop keyring. From the project directory, run:

```bash
python main.py
```

1. Open **Setup** to configure Gemini and check your project’s free-tier status in Google AI Studio. The app cannot verify billing.
2. Type a message or press **F4** to start Live. The microphone starts off.
3. Speak over a response or press **Esc** to interrupt. Use **Voice Volume** in the Command panel to adjust playback.
4. Press **F4** again to end the call. Turning the volume down to zero only silences the speaker.

With Gemini selected, Google processes submitted text and Live audio remotely and may use free-tier content for training. Check billing in AI Studio before connecting. Local commands work without a provider key.

## Live voice and local controls · alpha update

### Calls and model selection

- The orb stays moonlight blue for **Lyra** and crimson for **Hades**, even while listening. The red **MIC · LIVE** indicator and **End call** show when capture is on. The ring follows input while listening and playback while speaking.
- You can interrupt softly or press **Esc**. If Gemini interrupts a reply during recent local silence, the player can finish the audio already received. It cannot recover speech the server never sent. Playback holds at most 30 seconds ahead, and a full playback queue skips the reply.
- **F4** ends a call. An interrupted reply does not mean the connection died. The log separates interruptions from microphone or speaker errors, server closures, lost connections, safety stops and manual hang-ups.
- After a transient disconnect, **Reconnect · mic on** offers one fresh Gemini session within the original 15-minute limit. It starts only when clicked. It starts with voice actions off and no replay of audio, history or profile fields. A new F4 call is separate. Closing, switching roles or running out of quota never reconnects automatically.
- **Setup → Chat** selects Gemini 3.1 Flash-Lite or OpenRouter GLM 5.3 Free for both assistants. The choice survives restart. F4 stays on Gemini Live.
- After a Live failure, **GLM Free · text** selects the same text-only alternative. Set its key in **Hades → Code → Key settings**. Nothing from the call is forwarded. Each message requires **Send once** after review. The only inputs are the current typed text and persona instructions. The GLM endpoint and zero-price checks are the same as in Hades Code below. The provider may retain approved text. No paid retry or local model starts.

### Background calls and workspace moves

Start Live with **F4** and switch apps or workspaces as usual. On a desktop with a working system tray, choose **Tasks → To tray · keep mic on** during a call or minimize the window. The microphone stays live and Google still receives your speech. Click the tray microphone to return. Right-click to interrupt a reply, make playback quieter or louder for this call, or **End Live**. With Voice actions enabled, you can also say “End the call” or “Akhiri panggilan.” The muted tray icon lets you restore the dashboard after the call ends. Closing the dashboard ends the call. No call starts on login. Wake sessions and reconnects require a visible dashboard. If the tray is missing, keep the dashboard open on another workspace. A lock, missing safety sensor, CPU temperature of 88 °C or higher, or loss of the tray while hidden stops capture. Let the laptop cool before starting again.

Both assistants understand these typed and spoken requests on Hyprland with Lua dispatchers. For speech, enable **Voice actions**. The expanded **Hands-free apps** permission covers numbered workspaces and direct launches. Earlier installs may need to approve this expanded scope once.

| Request | Behavior |
|---|---|
| Open Spotify on workspace 2 | Moves the existing verified window or starts the app once and waits for its window. |
| Move it to workspace 5 | Moves the last verified single window within five minutes. If the app handed off to another process, name it explicitly. |
| Move Kitty from workspace three to five | Selects a single Kitty window on workspace 3, even if other workspaces have terminals. |
| Undo the last move | Returns the last moved window to its previous workspace if it is still there and unchanged. Also available as `/undo-move`. |
| Pindahkan terminal ke ruang kerja tiga | Moves a single verified Kitty window without starting a second terminal. |

**Tasks → Workspaces** (or `/workspaces`) shows registered apps and verified open windows. Pick the destination, then select an app to open or one exact window to move. **F5** refreshes the list. **Alt+D**, **Alt+A** and **Alt+W** focus the destination, app and window controls. The one-step undo is local to this run and never closes an app. Window titles and the workspace list stay local.

Specify one registered app and a workspace from 1 to 99. Placement does not follow the moved window. A new app may briefly take focus while opening. The assistant checks the window identity and destination locally. Multiple matches, unsupported executable wrappers, special workspaces, pinned, grouped or fullscreen windows can prevent placement. Check **Activity** for the result. A request that needs a separate approval must be repeated with the dashboard open.

### Voice actions and playback

1. Check **Voice actions** in Command before pressing **F4** or **Start Live**. By default, this enables input transcription for one call. **Remember** offers an optional separate confirmation to keep transcription on for manual calls with both roles. **Forget** removes this preference. Uncheck it to skip a single call. Replacing the reviewed key resets the preference. Wake and reconnect sessions always start with voice actions off. To inspect the prompt first, leave the composer empty and use **Review Context / Live** (Lyra) or **Context / Live** (Hades).
2. For direct launches, turn on **Tasks → Hands-free apps** before starting Live. This separate permission starts off by default. It covers Lyra and Hades and persists across restarts. Anyone the mic picks up could trigger a launch. Turn it off in Tasks at any time, including during a call. Removing saved voice actions, changing the reviewed key or changing the program list clears or invalidates the permission.
3. Say “Open a terminal and a browser.” The dashboard checks the complete request and recent speech, then gives you a short pause to cancel with **Esc**. Check the log for each result. English and Indonesian requests work, including “Tolong buka terminal dan browser.”
4. With hands-free off, review the exact app or workspace request in Command. Project actions, system reports and voice-requested volume changes still need **Allow once** or **Deny** within 12 seconds. Esc, ending the call, switching roles or speaking again can dismiss a pending request.

| Example | Local action |
|---|---|
| `Run a terminal`, `Open a browser for me` | Starts Kitty or Zen Browser from your home directory with no arguments. Dolphin, Antigravity, Spotify, Discord, LibreOffice and Steam are also supported when installed at verified paths. The earlier `Desktop, open Kitty` phrasing still works. |
| `Could you open a terminal and a browser for me?` | Opens up to three different registered apps in order. Each window is checked separately. |
| `Scan this project` | Hades displays a local report for the folder you linked. |
| `Change the title in this project` | Hades copies the approved words into an empty composer as a `/code` draft for the linked folder. End the call and press Enter to inspect the task. |
| `Desktop, show system status` | Displays local CPU, temperature, RAM and GPU readings. |
| `Desktop, set voice volume to 40 percent` | Sets playback for this call only, from 0 to 75%. It leaves the system mixer, microphone and saved level unchanged. Moving the slider manually updates the saved level. |

This option asks [Gemini Live](https://aistudio.google.com/api-reference/live) to transcribe the incoming speech it already receives. The dashboard checks the input transcript against a short command list and recent microphone activity. The [Live app tool](https://aistudio.google.com/docs/live-api/tools) advertises a fixed list of app names independent of what is installed. Gemini gets a receipt, never the local result. A tool request alone can only offer on-screen review. Hands-free execution requires matching speech and a completed turn or generation. A conflicting request or correction cancels the pending launch. If a transcript is missing, late or ambiguous, repeat a short request. The app discards the input transcript after processing each turn. An approved coding draft stays in the composer until you use or clear it. Neither the approval nor the local result goes back to Gemini. Avoid speaking private content into a Live call. Model replies and remote tool calls cannot authorize actions.

Use **Tasks → Local actions** for direct app shortcuts. A process starting and a window appearing are reported separately. A matching active window can belong to an existing instance. A launch may succeed even if window verification times out.

**Activity** or `/callstats` shows the current session’s recent local action results and a snapshot of the active or last Live call. It separates missing transcripts at turn end from late command matches and playback gaps. This view keeps no transcript or audio. The audio scheduler can hold small first packets for up to 120 ms initially, adapting up to 200 ms after gaps. A full opening buffer plays immediately. Interrupt discards buffered audio. First write measures the app’s delay from receiving audio to submitting samples to the player. Estimated gaps flag a depleted app queue. Neither number measures network latency or actual speaker output.

### What the assistants remember

**Memory** manages one editable local owner profile. Recent turns are separate for each assistant and stay in RAM. Each role keeps up to six short excerpts for review. Selecting a handoff explicitly can include an excerpt from the other role. Local identity questions work without sharing a name.

With the input empty, open **Review Context**. Check only the confirmed name or preferences you want Gemini to receive and inspect the preview. **Save Live fields** remembers up to 12 exact selections for subsequent manual Live calls with either role. It does not start a call. Use **Revoke saved sharing** to clear this permission. Edits and newly added facts need fresh review. Revoking Gemini or replacing its key resets saved sharing. Notes and recent turns are one-use only. Wake starts, recovery and text sends do not inherit saved Live fields. The local profile is plaintext, so keep credentials out of it.

### Local actions for both assistants

| Try | Result |
|---|---|
| `open my browser`, `open a terminal`, `open my file manager`, `open my editor` | Start a verified installation of Zen, Kitty, Dolphin or Antigravity. The log distinguishes process start, matching active windows and background windows verified by process ID and app class on Hyprland. |
| `/desktop` or **Setup → Local apps + files** | Pick a registered app. Clicking it starts it immediately without passing arguments. |
| `/files` | Browse your home folder and preview a small UTF-8 document as plain text. Up returns to the parent folder. |
| `/gpu` or hover over the GPU dial | Inspect driver-reported load and VRAM when available. Missing counters show as unavailable. |

The local browser checks up to 512 entries per directory, to a depth of 24 folders. It accepts supported text and source files up to 96 KiB. It excludes links, hidden paths, executables, other owners, other devices and known sensitive paths. The viewer cannot run code or send files. Direct typed requests and local controls retain immediate launches. Hands-free voice launches are limited to registered applications without arguments. Document contents cannot launch apps. There is no general shell, delete or privileged action.

The AMD reading uses [Linux amdgpu counters](https://docs.kernel.org/gpu/amdgpu/thermal.html). The integrated 660M label requires both the Rembrandt device ID and [Ryzen 5 6600H](https://www.amd.com/en/support/downloads/drivers.html/processors/ryzen/ryzen-6000-series/amd-ryzen-5-6600h.html). Driver VRAM is distinct from all shared system memory.

## Hades Code 2.0 · project workspace

Switch to **Hades → Code** or type `/code` followed by a question. This workspace has its own model selection and shares the OpenRouter key with optional GLM chat. No Gemini key is needed for Code. Closing the workspace discards its current task and undo state.

1. Check your organization's [Groq limits](https://console.groq.com/docs/rate-limits). Use a **Free** organization with billing disabled. Create a [Groq API key](https://console.groq.com/keys) and enter it under **Code → Key settings → Save / replace**. It goes to the desktop keyring through Secret Service. The app cannot verify account billing, so check before each send. If unsure, cancel.
2. **Review request** shows the body for `openai/gpt-oss-120b`. Inspect it, check the consent box and choose **Send once**. A provider may process or retain shared content. Local memory, chat history, credentials for other services and Live audio are excluded.
3. Optionally select OpenRouter in the Code dropdown and save a separate [OpenRouter key](https://openrouter.ai/keys) there. After a quota or availability failure, **Review GLM Free** offers a separate request. You can decline. Hades rechecks the [GLM 5.3 Free endpoint](https://openrouter.ai/api/v1/models/z-ai/glm-5.3:free/endpoints) before sending. Only `z-ai/glm-5.3:free` via `decart/fp4` is allowed, with zero price caps, tool support required and provider fallback disabled. Missing or changed eligibility blocks the request. No paid credits are required. **Forget key** removes the selected provider's local key.

### Ask Hades about a folder

Click **Tasks → Choose project** or type **Scan this project** on the Hades dashboard and choose a project under your home folder. **No** scans it once. **Yes** remembers one folder for later requests, including after a restart. You can also select **Code → Link…**. To switch, select and link another folder. Use **Forget** or `/project forget` to revoke access without changing any source files.

- **Scan this project** builds a fresh local index on demand. The report includes file types, folders, possible entry points, test paths and up to 24 paths. Larger searches show a partial result notice at the scan limit. Open **Code** for the tree.
- **Find checkout in this project** or `/project checkout` searches paths and content. Matches inside files include the first matching line. Press **Esc** to cancel a dashboard scan.
- **Fix checkout in this project** opens Code with your task. **Find files for task** ranks files by words in the task, filenames and content. **Add suggestions** selects the files that fit. Review the selection before sending. You can always use `/code` with a custom task.

The link stores the relative folder path and filesystem identity locally. It grants read access for requested scans and opening Code. No provider key is needed to scan. Hades rebuilds the index when asked, without a background watcher. The report is a local inventory, so it can miss files outside the scan rules. Sending a coding request, applying a patch and running tests each require separate approval.

### Find code and review a request

1. **Choose folder to scan…** opens a folder you own under your home directory. **Link** remembers your selection. With no selected files, a request like **scan this project** shows **Scan locally** instead of a provider request. Search paths or file contents locally using a literal phrase. The tree shows relative paths and the first matching line number. **Cancel** stops a scan.
2. Check files in the tree or use **Add file**. Inspect each selected snapshot before sharing. The limit is six existing files, 12,000 bytes per file and 36,000 bytes total. Use non-executable UTF-8 files with LF endings. Supported formats include Python, JavaScript, TypeScript, HTML, CSS, Java, C/C++, Go, Rust, JSON and Markdown.
3. Enter the task and choose **Review request**. The outbound body includes the relative paths and complete contents of selected files. The tree, search queries, home path and unselected files stay local. Check for private data before **Send once**. Filters can miss secrets. Each change of provider needs a fresh review.

Files above 12,000 bytes through 128 KiB are **search only**. They can appear in local results but cannot be shared or patched through Code. The report marks partial scans and explains skipped entries. Search stops after two seconds, 3,000 entries, roughly 2 MB of source or 180 results. It skips links, special files, hidden folders, common caches, binary data and suspected private material. It checks a conservative subset of nested `.gitignore` rules and does not re-include negated paths. **Limit reached** means results are partial. Select a narrower folder or use **Add file** for a known path.

### Inspect, apply and undo

Hades can answer in prose or propose one unique replacement per selected file. Use the dropdown to inspect the plan and each diff. **Review patch** shows the project, paths, sizes, before and after hashes, and all changes. Read the complete proposal before approving it. Automated checks reject malformed and high-risk patterns but cannot establish that code is safe.

Hades checks all source snapshots again, writes one file at a time using atomic replacement, then verifies the saved contents. If a write fails it attempts to restore previously changed files. Avoid concurrent editing. A multi-file update can be interrupted, and rollback can be incomplete. Inspect any paths flagged by Hades. **Undo patch** asks before restoring the whole last change and refuses stale snapshots. Undo is kept in memory until another write, a project change or closing Code. There is no file creation, deletion or rename action.

### Check behavior locally

**Check Python** checks syntax without executing project code. For a functional check, select only Python files including a top-level `test_*.py` and its required modules. **Run tests** shows the exact argument list, working directory, limits and source snapshots. Approving executes Python code, including imports. Only run code you trust. Use **Cancel tests** to stop it.

The runner uses Bubblewrap on Linux and standard-library unittest discovery. It runs in a new network and process namespace with read-only copies of selected files under `/project`, system runtime libraries, a cleared environment and a temporary 4 MiB scratch area. The real project and home are not mounted. Limits include six seconds elapsed, three CPU seconds, 192 MiB address space and 16 KiB of output. There is no package installation, model-triggered execution or automatic host retry. If isolation is unavailable, any manual command shown is for review in a separate sandbox. An exit code describes that run only. Inspect the number of tests and the untrusted output before drawing conclusions.

## Milestones

- Live playback now adapts to uneven packet delivery. The dashboard adds grouped launches, review status and per-call timing. Hades can scan a linked project directly from Tasks and report larger search-only sources. Tests used simulated audio and providers, disposable project fixtures and isolated Wayland app launches. Real headset and network conditions still require a live trial.

- Both dashboards recognize natural app requests in text and opted-in Live calls. Hades adds a revocable project link, on-demand local reports, file suggestions and reviewed spoken task drafts.

- Live action review adds per-call voice proposals, role-colored orbs, a separate mic indicator and improved handling of buffered replies. Synthetic audio and simulated connection tests cover both dashboards. Real-room echo, speech recognition and provider timing need live testing.
- [Interruptible voice alpha](https://github.com/nocturnnnnn/Lyra-Hades/milestone/1) shipped with the reactive dashboard and per-voice volume. Real-room echo handling still needs field checks.
- Hades Code 2.0 adds local project search, selected multi-file requests, reviewed patches, whole-patch undo and isolated Python tests. The desktop flow was tested with simulated providers and disposable projects. Authenticated provider responses still need a user trial.
