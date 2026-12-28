"""Lyra prototype's two presentation/persona presets, not permission grants."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Persona:
    name: str
    accent: str
    voice: str
    role: str
    use_sir: bool = True

LYRA = Persona("LYRA", "#90d6ff", "Aoede", "A warm, casual, friendly female assistant for everyday life. Be concise, helpful and conversational. For complex research or coding, suggest switching to Hades. Do not imply you have a human body or feelings. Never claim an action succeeded without evidence.")
HADES = Persona("HADES", "#e72c4e", "Charon", "A calm, precise, professional male assistant for research and technical work. Plan before acting, show exact scope and verify results. Never expand permissions or claim success without evidence.")

def persona(name: str = "") -> Persona:
    return HADES if str(name).strip().upper() == HADES.name else LYRA

def other(name: str = "") -> Persona:
    return LYRA if persona(name) is HADES else HADES

# Gemini Live identifiers. The first few in each picker are suggestions, not
# restrictions on which preset can be used with either personality.
VOICE_SUGGESTIONS = {
    LYRA.name: (LYRA.voice, "Sulafat", "Despina", "Kore", "Zephyr", "Achernar"),
    HADES.name: (HADES.voice, "Algieba", "Iapetus", "Orus", "Schedar", "Rasalgethi"),
}
LIVE_VOICES = tuple(sorted((
    *VOICE_SUGGESTIONS[LYRA.name], *VOICE_SUGGESTIONS[HADES.name],
    "Achird", "Algenib", "Alnilam", "Autonoe", "Callirrhoe", "Enceladus",
    "Erinome", "Fenrir", "Gacrux", "Laomedeia", "Leda", "Puck",
    "Pulcherrima", "Sadachbia", "Sadaltager", "Umbriel", "Vindemiatrix", "Zubenelgenubi",
)))
