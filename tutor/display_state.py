"""Verify X11 window-manager state; SDL's cached visibility is insufficient at boot."""
import subprocess


def is_fullscreen(pygame):
    if not pygame.display.get_active():
        return False
    window = pygame.display.get_wm_info().get("window")
    if not window:
        return True  # Non-X11/headless backends do not expose an X window ID.
    try:
        result = subprocess.run(["xprop", "-id", str(window), "_NET_WM_STATE"],
            capture_output=True, text=True, timeout=1)
    except (OSError, subprocess.SubprocessError):
        return True  # Preserve the SDL fallback if the diagnostic tool is unavailable.
    if result.returncode:
        return False
    _, _, values = result.stdout.partition("=")
    return "_NET_WM_STATE_FULLSCREEN" in {value.strip() for value in values.split(",")}
