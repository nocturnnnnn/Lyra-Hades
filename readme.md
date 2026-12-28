# Lyra & Hades

A personal voice assistant for Arch Linux and Hyprland, built on [Mark-LVIII](https://github.com/FatihMakes/Mark-LVIII) by **FatihMakes**.

**Original work © 2026 FatihMakes.** This noncommercial fork by [nocturnnnnn](https://github.com/nocturnnnnn) retains the [Creative Commons Attribution–NonCommercial 4.0 license](LICENSE). The fork adapts the original dashboard and adds two personalities, revised voice handling and local controls.

## One dashboard, two voices

| | Lyra | Hades |
|---|---|---|
| Style | Warm, conversational | Calm, analytical |
| Best for | Everyday questions and conversation | Research discussion and technical explanations |
| Voice | Aoede | Charon |
| HUD | Moonlight blue | Crimson |

Click the name in the upper-left corner to switch. Changing personalities ends an active call. Each voice remembers its own playback volume, starting at 55%.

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

## Current milestone

[0.1.0-alpha.1 · Interruptible voice prototype](https://github.com/nocturnnnnn/Lyra-Hades/milestone/1)

The dashboard supports text chat, live calls, reconnecting, reactive audio rings and temperature-aware animation. The current entry point keeps unrestricted desktop automation disabled.

The next field check is whether soft interruptions work consistently over both speakers and headphones without room echo cutting off replies.
