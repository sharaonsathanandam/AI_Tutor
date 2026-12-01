"""Small, in-memory controls for a cloud conversation; no transcript storage."""
import unicodedata


def words(text):
    # Keep Tamil combining marks, which str.isalnum() would discard.
    return " ".join("".join(c if unicodedata.category(c)[0] in "LMN" else " "
                           for c in text.casefold()).split())


SLEEP = {"go to sleep", "sleep now", "goodbye", "bye bye", "bye lib",
         "தூங்கு", "போதும்", "பை பை"}
VOICE_ONLY = {"just talk", "no pictures", "voice only", "படம் வேண்டாம்"}
VISUALS = {"show pictures", "pictures please", "படம் காட்டு"}


class LiveControls:
    def __init__(self):
        self.voice_only = False
        self.input_text = ""
        self.reason = ""

    def transcript(self, text, finished=False):
        self.input_text = (self.input_text + text)[-400:]
        command = words(self.input_text)
        action = ("sleep" if command in SLEEP else "voice_only" if command in VOICE_ONLY
                  else "visuals" if command in VISUALS else None)
        if finished or action:
            self.input_text = ""
        return action

    def apply(self, action):
        if action == "sleep":
            self.reason = "sleep"
        elif action in ("voice_only", "visuals"):
            self.voice_only = action == "voice_only"
        else:
            return {"error": "Unsupported conversation control"}
        return {"ok": True, "voice_only": self.voice_only}


def control_declaration():
    return {
        "name": "conversation_control",
        "description": "Only when the user asks: end this conversation, hide pictures, or allow pictures.",
        "behavior": "BLOCKING",
        "parameters": {"type": "OBJECT", "properties": {
            "action": {"type": "STRING", "enum": ["sleep", "voice_only", "visuals"]}},
            "required": ["action"]},
    }
