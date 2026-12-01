"""Small local language helpers; no translation service or persisted speech."""
import re


def has_tamil(text):
    return any('\u0b80' <= char <= '\u0bff' for char in text)


def speech_segments(text):
    """Use the Tamil voice for Tamil and the existing voice for English spans."""
    if not has_tamil(text):
        return [('en', text)]
    parts = re.split(r"([A-Za-z][A-Za-z0-9 '\u2019-]*)", text)
    return [('ta' if has_tamil(part) else 'en', part.strip()) for part in parts
            if any(char.isalnum() for char in part)]


def cue(name, language='en'):
    phrases = {
        'think': ('Let me think.', 'கொஞ்சம் யோசிக்கிறேன்.'),
        'retry': ('I missed that. Could you try again?', 'சரியாகக் கேட்கவில்லை. மறுபடியும் சொல்றியா?'),
        'slow': ('I need a moment. Please try again.', 'கொஞ்சம் நேரம் வேண்டும். மறுபடியும் முயற்சி செய்யலாம்.'),
        'bye': ('Bye for now.', 'பிறகு பேசலாம். போயிட்டு வா!'),
        'voice': ("Sure. Let's just talk.", 'சரி, நாம பேசலாம்.'),
        'pictures': ('I can show pictures when they help.', 'தேவைப்பட்டால் படம் காட்டுகிறேன்.'),
    }
    return phrases[name][language == 'ta']
