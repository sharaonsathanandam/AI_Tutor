"""Bounded PCM streaming via the Pi's existing PulseAudio utilities."""
import asyncio
from array import array
import math
import shutil
import sys
import time


class AudioBufferOverflow(RuntimeError):
    pass


class SpeakerPlaybackError(RuntimeError):
    pass


class MicrophoneReadError(RuntimeError):
    pass


def pcm_level(data):
    samples = array("h")
    samples.frombytes(data[:len(data)//2*2])
    if sys.byteorder != "little":
        samples.byteswap()
    return min(1.0, math.sqrt(sum(s*s for s in samples)/max(1, len(samples)))/12000)


class PulseAudio:
    def __init__(self, emit, source=None, sink=None):
        self.emit, self.source, self.sink = emit, source, sink
        self.queue = asyncio.Queue(maxsize=250)  # At most ten seconds of 24 kHz PCM.
        self.player = self.recorder = None
        self.generation = 0
        self.started_turn = None
        self.speech_frames = 0
        self.queue_peak = 0

    async def validate(self):
        for program in ("parec", "pacat", "pactl"):
            if not shutil.which(program):
                raise RuntimeError("PulseAudio tools are required for live audio.")
        if not self.source:
            process = await asyncio.create_subprocess_exec("pactl", "get-default-source", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            output, _ = await process.communicate()
            self.source = output.decode().strip()
        if not self.source or self.source.endswith(".monitor"):
            raise RuntimeError("Choose a physical microphone; the default source is a playback monitor.")
        process = await asyncio.create_subprocess_exec("pactl", "list", "short", "sources", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        output, _ = await process.communicate()
        sources = [line.split()[1] for line in output.decode().splitlines() if len(line.split()) >= 2]
        if self.source not in sources:
            raise RuntimeError("The configured microphone is unavailable.")

    async def capture(self, session, blob_type):
        self.recorder = await asyncio.create_subprocess_exec("parec", "--raw", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=40", "--device=" + self.source,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        while True:
            try:
                data = await self.recorder.stdout.readexactly(1280)  # 40 ms, mono PCM16.
            except asyncio.IncompleteReadError:
                raise MicrophoneReadError('Microphone stream ended') from None
            self.speech_frames = self.speech_frames+1 if pcm_level(data) > .05 else 0
            if self.speech_frames >= 3:
                self.emit("input_activity", None, 0)
            await session.send_realtime_input(audio=blob_type(data=data, mime_type="audio/pcm;rate=16000"))

    async def enqueue(self, data, turn):
        if not isinstance(data, bytes) or len(data) % 2 or len(data) > 2_000_000:
            raise ValueError("Invalid audio payload")
        generation = self.generation
        for offset in range(0, len(data), 1920):
            try:
                # Never stall the socket reader behind playback: it must remain
                # available to receive barge-in and sleep messages immediately.
                self.queue.put_nowait((generation, turn, data[offset:offset+1920]))
                self.queue_peak = max(self.queue_peak, self.queue.qsize())
            except asyncio.QueueFull:
                raise AudioBufferOverflow("Live audio buffer exceeded its limit") from None

    async def playback(self):
        while True:
            generation, turn, data = await self.queue.get()
            try:
                if generation != self.generation:
                    continue
                if self.player is None:
                    command = ["pacat", "--playback", "--raw", "--format=s16le", "--rate=24000", "--channels=1", "--latency-msec=40"]
                    if self.sink:
                        command += ["--device=" + self.sink]
                    self.player = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                if turn != self.started_turn:
                    self.started_turn = turn
                    self.emit("audio_start", {"time": time.monotonic() + .04}, turn)
                started = time.monotonic()
                self.player.stdin.write(data)
                await self.player.stdin.drain()
                self.emit("level", pcm_level(data), turn)
                await asyncio.sleep(max(0, len(data)/48000 - (time.monotonic()-started)))
                if self.queue.empty():
                    self.emit("audio_idle", None, turn)
            except (BrokenPipeError, ConnectionResetError):
                if generation == self.generation:
                    raise SpeakerPlaybackError("Speaker playback stopped") from None
            finally:
                self.queue.task_done()

    async def interrupt(self):
        self.generation += 1
        while not self.queue.empty():
            try:
                self.queue.get_nowait()
                self.queue.task_done()
            except asyncio.QueueEmpty:
                break
        player, self.player = self.player, None
        await self.terminate(player)
        self.started_turn = None

    @staticmethod
    async def terminate(process):
        if process and process.returncode is None:
            try:
                process.terminate()
                await asyncio.wait_for(process.wait(), 2)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
            except ProcessLookupError:
                pass

    async def close(self):
        await self.interrupt()
        await self.terminate(self.recorder)
        self.recorder = None
