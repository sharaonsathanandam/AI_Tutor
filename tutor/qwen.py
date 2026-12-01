"""Loopback-only model adapter (Qwen or Gemma) and bounded visual selection."""
import copy
import json
import os
import urllib.request

from .demos import demo_payload
from .protocol import parse_scene
from .languages import has_tamil

VISUALS = {"fall": 0, "orbit": 1, "push": 2, "up": 3, "key": 4,
           "particles": 5, "solid": 6, "wave": 7, "wings": 8, "zero": 9, "ring": 10}
SCHEMA = {"type": "object", "additionalProperties": False,
          "required": ["say", "visual", "points"], "properties": {
              "say": {"type": "string", "minLength": 1, "maxLength": 180},
              "visual": {"type": "string", "enum": [*VISUALS, "sketch"]},
              "points": {"type": "array", "maxItems": 8, "items": {
                  "type": "array", "minItems": 2, "maxItems": 2,
                  "items": {"type": "integer", "minimum": 80, "maximum": 400}}}}}
PROMPT = """You are Lib, a friendly AI companion for a five-year-old. Chat naturally
about their day, likes, feelings, pretend games and questions. Follow the conversation;
do not turn every chat into a lesson. Use English, 1-2 short sentences, at most 24
words; ask at most one follow-up. Wait for the child. Never invent their words or
claim you see them or have personal experiences. Admit uncertainty. Never request
personal details or secrets. For unsafe activities ask a grown-up; give no dangerous
instructions. Learning should be child-led Montessori observation, one concept at a
time, without lectures, quizzes, rewards or 'you are wrong'.
Gravity pulls down; sideways pushes do not change falling speed. Stronger upward
pushes go higher. Ask the push direction if unclear. Do not invent physics facts.
Return JSON: {"say":"spoken reply","visual":"ring","points":[]}.
Default to ring for ordinary chat. Illustrate only when requested or helpful:
fall=falling ball, orbit=planet, push=arrows, up=upward arrow, key=turning key,
particles=moving dots, solid=still dots, wave, wings=flapping, zero.
For sketch use 2-8 [x,y] points within 80..400; otherwise points=[]. Match the
picture to the explanation. Never insist on watching the screen.
"""


def visual_scene(reply):
    if not isinstance(reply, dict) or set(reply) - {"say", "visual", "points"}:
        raise ValueError("Invalid offline reply")
    speech = reply.get("say")
    if not isinstance(speech, str) or not speech.strip() or len(speech) > (360 if has_tamil(speech) else 180):
        raise ValueError("Invalid offline speech")
    if len(speech.split()) > 36 or any(ord(c) < 32 for c in speech):
        raise ValueError("Offline speech exceeds limits")
    choice = reply.get("visual", "ring")
    payload = copy.deepcopy(demo_payload(VISUALS.get(choice, 10)))
    if choice == "sketch":
        payload["render"] = [{"primitive": "draw_path", "id": "sketch",
            "points": reply.get("points", []), "color": "amber", "duration_ms": 1500}]
    payload["audio_cue"] = speech.strip()
    payload["period"] = "explore"
    scene = parse_scene(payload)
    if scene.rejected:
        payload["render"] = [{"primitive": "audio_ring", "color": "green"}]
    return payload


class QwenConversation:
    def __init__(self):
        self.history = []
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def reply(self, text, voice_only=False, language='auto'):
        if not isinstance(text, str) or not text.strip() or len(text) > 400:
            raise ValueError("Invalid utterance")
        bilingual = os.environ.get('TUTOR_MULTILINGUAL') == '1'
        prompt = PROMPT
        if bilingual:
            prompt = prompt.replace('Use English, 1-2 short sentences',
                'Use English or simple spoken Tamil, 1-2 short sentences')
            prompt += '\nFor Tamil use Tamil script and familiar child-friendly words. Natural English words are OK. '
            prompt += {'en': 'Reply in English.', 'ta': 'Reply in simple spoken Tamil.',
                       'auto': 'Match the language of the latest child message; Tamil for Tamil or mixed Tamil-English.'}.get(language, 'Match the child language.')
        prompt += ("\nVoice-only mode: use ring and empty points. Do not mention pictures or watching.\n" if voice_only else "")
        messages = [{"role": "system", "content": prompt}, *self.history[-4:],
                    {"role": "user", "content": text}]
        schema = copy.deepcopy(SCHEMA)
        if bilingual:
            schema['properties']['say']['maxLength'] = 360
        body = {"messages": messages, "max_tokens": 256 if bilingual else 160, "temperature": .3,
                "response_format": {"type": "json_object", "schema": schema}, "stream": False}
        if os.environ.get('TUTOR_BACKEND') == 'gemma':
            body['chat_template_kwargs'] = {'enable_thinking': False}
        request = urllib.request.Request("http://127.0.0.1:8081/v1/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
        with self.opener.open(request, timeout=85 if bilingual else 45) as response:
            data = response.read(32769)
        if len(data) > 32768:
            raise ValueError("Oversized offline response")
        result = json.loads(data)["choices"][0]
        if result.get("finish_reason") == "length":
            raise ValueError("Truncated offline reply")
        content = result["message"]["content"]
        payload = visual_scene(json.loads(content))
        if voice_only:
            payload["render"] = [{"primitive": "audio_ring", "color": "green"}]
        self.history = [*self.history[-4:], {"role": "user", "content": text},
                        {"role": "assistant", "content": content}]
        return payload
