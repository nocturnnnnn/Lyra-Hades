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

## Call recovery and local controls · alpha update

### Calls and model selection

- **Your mic** is red. **Lyra speaking** is moonlight blue and **Hades speaking** is crimson. The labels indicate the speaker and the ring responds to local sound levels.
- **F4** ends a call. An interrupted reply does not mean the connection died. The log separates interruptions from microphone or speaker errors, server closures, lost connections, safety stops and manual hang-ups.
- After a transient disconnect, **Reconnect · mic on** offers one fresh Gemini session within the original 15-minute limit. It starts only when clicked. It does not replay audio, history or profile fields. A new F4 call is separate. Closing, switching roles or running out of quota never reconnects automatically.
- **Setup → Chat** selects Gemini 3.1 Flash-Lite or OpenRouter GLM 5.3 Free for both assistants. The choice survives restart. F4 stays on Gemini Live.
- After a Live failure, **GLM Free · text** selects the same text-only alternative. Set its key in **Hades → Code → Key settings**. Nothing from the call is forwarded. Each message requires **Send once** after review. The only inputs are the current typed text and persona instructions. The GLM endpoint and zero-price checks are the same as in Hades Code below. The provider may retain approved text. No paid retry or local model starts.

### What the assistants remember

**Memory** manages one editable local owner profile. Recent turns are separate for each assistant and stay in RAM. Each role keeps up to six short excerpts for review. Selecting a handoff explicitly can include an excerpt from the other role. Local identity questions work without sharing a name.

With the input empty, open **Review Context**. Check only the confirmed name or preferences you want Gemini to receive and inspect the preview. **Save Live fields** remembers up to 12 exact selections for subsequent manual Live calls with either role. It does not start a call. Use **Revoke saved sharing** to clear this permission. Edits and newly added facts need fresh review. Revoking Gemini or replacing its key resets saved sharing. Notes and recent turns are one-use only. Wake starts, recovery and text sends do not inherit saved Live fields. The local profile is plaintext, so keep credentials out of it.

### Local actions for both assistants

| Try | Result |
|---|---|
| `open my browser`, `open a terminal`, `open my file manager`, `open my editor` | Start a verified installation of Zen, Kitty, Dolphin or Antigravity. The log distinguishes process start from a matching active window on Hyprland. |
| `/desktop` or **Setup → Local apps + files** | Pick a registered app. Clicking it starts it immediately without passing arguments. |
| `/files` | Browse your home folder and preview a small UTF-8 document as plain text. Up returns to the parent folder. |
| `/gpu` or hover over the GPU dial | Inspect driver-reported load and VRAM when available. Missing counters show as unavailable. |

The local browser checks up to 512 entries per directory, to a depth of 24 folders. It accepts supported text and source files up to 96 KiB. It excludes links, hidden paths, executables, other owners, other devices and known sensitive paths. The viewer cannot run code or send files. Only direct composer actions and local controls launch apps. Voice, model replies and document contents have no execution authority. There is no general shell, delete or privileged action.

The AMD reading uses [Linux amdgpu counters](https://docs.kernel.org/gpu/amdgpu/thermal.html). The integrated 660M label requires both the Rembrandt device ID and [Ryzen 5 6600H](https://www.amd.com/en/support/downloads/drivers.html/processors/ryzen/ryzen-6000-series/amd-ryzen-5-6600h.html). Driver VRAM is distinct from all shared system memory.

## Hades Code · optional preview

Switch to **Hades → Code** or type `/code` followed by a question. This workspace has its own model selection and shares the OpenRouter key with optional GLM chat. No Gemini key is needed for Code. Closing the workspace discards its current task and undo state.

1. Check your organization's [Groq limits](https://console.groq.com/docs/rate-limits). Use a **Free** organization with billing disabled. Create a [Groq API key](https://console.groq.com/keys) and enter it under **Code → Key settings → Save / replace**. It goes to the desktop keyring through Secret Service. The app cannot verify account billing, so check before each send. If unsure, cancel.
2. **Review request** shows the body for `openai/gpt-oss-120b`. Inspect it, check the consent box and choose **Send once**. A provider may process or retain shared content. Local memory, chat history, credentials for other services and Live audio are excluded.
3. Optionally select OpenRouter in the Code dropdown and save a separate [OpenRouter key](https://openrouter.ai/keys) there. After a quota or availability failure, **Review GLM Free** offers a separate request. You can decline. Hades rechecks the [GLM 5.3 Free endpoint](https://openrouter.ai/api/v1/models/z-ai/glm-5.3:free/endpoints) before sending. Only `z-ai/glm-5.3:free` via `decart/fp4` is allowed, with zero price caps, tool support required and provider fallback disabled. Missing or changed eligibility blocks the request. No paid credits are required. **Forget key** removes the selected provider's local key.

### Review one Python change

Choose an owned project under your home folder and select one existing UTF-8 Python file with LF line endings, up to 12,000 bytes. The whole selected file goes into the request preview. Secret checks can miss private data, so review the source yourself. Ask for one targeted change. Hades may answer in prose or propose a replacement. The app builds the diff locally. **Review edit** requires a separate approval before writing. Changed originals invalidate the proposal.

After applying, the app reads the file back and checks Python syntax. **Undo edit** restores the previous content after confirmation, until the next edit, file selection or close. No project scripts, test commands, shell or dependency installers run. A syntax check does not establish correct behavior.

## Milestones

- [Interruptible voice alpha](https://github.com/nocturnnnnn/Lyra-Hades/milestone/1) shipped with the reactive dashboard and per-voice volume. Real-room echo handling still needs field checks.
- Hades Code adds reviewed provider routing and single-file changes. Its checks use simulated provider replies, isolated Qt sessions and public model metadata. Authenticated inference and edits to real projects remain unverified.
