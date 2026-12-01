"""Conversation inactivity timer; never opens a session itself."""
import time


class IdleTimer:
    def __init__(self, seconds=30, clock=time.monotonic):
        if not 10 <= seconds <= 60:
            raise ValueError("Inactivity limit must be 10–60 seconds")
        self.seconds, self.clock = seconds, clock
        self.last_activity = clock()

    def touch(self):
        self.last_activity = self.clock()

    def expired(self):
        return self.clock()-self.last_activity >= self.seconds


class ReplyTimer:
    """Bound an acknowledged question's wait for first audio, separately from idle."""
    def __init__(self, seconds=30, clock=time.monotonic):
        self.seconds, self.clock = seconds, clock
        self.started = None
        self.has_audio = False

    @property
    def pending(self):
        return self.started is not None

    def request(self):
        self.started, self.has_audio = self.clock(), False

    def visual(self):
        if not self.pending and not self.has_audio:
            self.request()

    def received_audio(self):
        self.started, self.has_audio = None, True

    def expired(self):
        return self.pending and self.clock()-self.started >= self.seconds
