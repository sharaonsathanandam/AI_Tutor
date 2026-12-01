"""Keep a paired local echo-cancel microphone/speaker available for conversation."""
import subprocess
from .mic_setup import pactl

SOURCE = "Tutor_Echo_Mic"
SINK = "Tutor_Echo_Speaker"


def ensure_echo():
    sources = pactl("list", "short", "sources")
    sinks = pactl("list", "short", "sinks")
    if SOURCE in sources and SINK in sinks:
        return True
    if "Tutor_USB_Mic" not in sources or "HDMI-Playback" not in sinks:
        return False
    # Remove only our incomplete filter, e.g. after a USB reconnect.
    for row in pactl("list", "short", "modules").splitlines():
        if "module-echo-cancel" in row and f"source_name={SOURCE}" in row:
            pactl("unload-module", row.split()[0])
    pactl("load-module", "module-echo-cancel", "source_master=Tutor_USB_Mic",
          "sink_master=HDMI-Playback", f"source_name={SOURCE}", f"sink_name={SINK}",
          "aec_method=webrtc", "rate=48000", "channels=1",
          'aec_args="analog_gain_control=0 digital_gain_control=0 noise_suppression=1"')
    return True


def conversation_devices(source, sink):
    """Only enable barge-in when BOTH sides use the matching AEC filter."""
    if source not in (None, "Tutor_USB_Mic", SOURCE) or sink not in (None, "HDMI-Playback", SINK):
        return source or "Tutor_USB_Mic", sink, False
    try:
        if SOURCE in pactl("list", "short", "sources") and SINK in pactl("list", "short", "sinks"):
            return SOURCE, SINK, True
    except (OSError, subprocess.SubprocessError):
        pass
    return "Tutor_USB_Mic", sink if sink != SINK else None, False
