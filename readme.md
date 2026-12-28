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

Gemini processes submitted messages and live call audio remotely. **Review Context** lets you choose additional information to share.

## Hades Code · optional preview

Switch to **Hades → Code** or type `/code` followed by a question. This workspace is independent of the normal Gemini composer and Live voice. No Gemini key is needed for Code. Closing the workspace discards its current task and undo state.

1. Check your organization's [Groq limits](https://console.groq.com/docs/rate-limits). Use a **Free** organization with billing disabled. Create a [Groq API key](https://console.groq.com/keys) and enter it under **Code → Key settings → Save / replace**. It goes to the desktop keyring through Secret Service. The app cannot verify account billing, so check before each send. If unsure, cancel.
2. **Review request** shows the body for `openai/gpt-oss-120b`. Inspect it, check the consent box and choose **Send once**. A provider may process or retain shared content. Local memory, chat history, credentials for other services and Live audio are excluded.
3. Optionally select OpenRouter in the Code dropdown and save a separate [OpenRouter key](https://openrouter.ai/keys) there. After a quota or availability failure, **Review GLM Free** offers a separate request. You can decline. Hades rechecks the [GLM 5.3 Free endpoint](https://openrouter.ai/api/v1/models/z-ai/glm-5.3:free/endpoints) before sending. Only `z-ai/glm-5.3:free` via `decart/fp4` is allowed, with zero price caps, tool support required and provider fallback disabled. Missing or changed eligibility blocks the request. No paid credits are required. **Forget key** removes the selected provider's local key.

### Review one Python change

Choose a project and select one existing UTF-8 Python file with LF line endings, up to 12,000 bytes. The whole selected file goes into the request preview. Secret checks can miss private data, so review the source yourself. Ask for one targeted change. Hades may answer in prose or propose a replacement. The app builds the diff locally. **Review edit** requires a separate approval before writing. Changed originals invalidate the proposal.

After applying, the app reads the file back and checks Python syntax. **Undo edit** restores the previous content after confirmation, until the next edit, file selection or close. No project scripts, test commands, shell or dependency installers run. A syntax check does not establish correct behavior.

## Milestones

- [Interruptible voice alpha](https://github.com/nocturnnnnn/Lyra-Hades/milestone/1) shipped with the reactive dashboard and per-voice volume. Real-room echo handling still needs field checks.
- Hades Code adds reviewed provider routing and single-file changes. Its checks use simulated provider replies, isolated Qt sessions and public model metadata. Authenticated inference and edits to real projects remain unverified.
