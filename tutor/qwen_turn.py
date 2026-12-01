"""One cancellable local inference request; only pipe IPC, never transcript files."""
import json
import sys
from .qwen import QwenConversation
from .safety import install_offline_network_guard


def main():
    install_offline_network_guard()
    data = sys.stdin.buffer.read(16385)
    if len(data) > 16384:
        raise ValueError("Oversized turn")
    request = json.loads(data)
    conversation = QwenConversation()
    conversation.history = request["history"][-4:]
    result = conversation.reply(request["text"], voice_only=request.get("voice_only", False),
                                language=request.get('language', 'auto'))
    print(json.dumps({"scene": result, "history": conversation.history}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Provider-independent local errors; don't print speech or generated content.
        raise SystemExit(1)
