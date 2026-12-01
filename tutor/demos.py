"""Local example data. These are demonstrations, not simulated child responses."""
DEMOS = [
    {"name": "A falling ball", "period": "introduction", "audio_cue": "See the red ball. Watch it drop.", "render": [
        {"primitive": "draw_circle", "id": "ball", "x": 320, "y": 105, "radius": 27, "fill": True, "color": "red"},
        {"primitive": "draw_line", "id": "ground", "points": [[185, 390], [455, 390]], "color": "ink"},
        {"primitive": "translate_object", "id": "ball", "move_y": 257, "start_ms": 2400, "duration_ms": 2000}]},
    {"name": "A gentle orbit", "period": "introduction", "audio_cue": "See the small dot. It goes round and round.", "render": [
        {"primitive": "draw_circle", "id": "sun", "x": 320, "y": 240, "radius": 40, "fill": True, "color": "yellow"},
        {"primitive": "draw_circle", "id": "planet", "x": 470, "y": 240, "radius": 18, "fill": True, "color": "green"},
        {"primitive": "orbit", "id": "planet", "cx": 320, "cy": 240, "radius": 150, "turns": 2, "duration_ms": 14000}]},
    {"name": "Two pushes", "period": "association", "audio_cue": "See these two lines. A long line shows a big push.", "render": [
        {"primitive": "draw_arrow", "id": "short", "points": [[190, 150], [290, 150]], "color": "green", "width": 6},
        {"primitive": "draw_arrow", "id": "long", "points": [[190, 310], [450, 310]], "color": "green", "width": 6}]},
    {"name": "Which direction?", "period": "recall", "audio_cue": "This line points up. A push can go up.", "render": [
        {"primitive": "draw_arrow", "id": "up", "points": [[320, 370], [320, 110]], "color": "green", "width": 6}]},
    {"name": "A tiny key", "period": "explore", "audio_cue": "See the key. It can slide and turn.", "render": [
        {"primitive": "draw_path", "id": "key", "points": [[150,200],[205,200],[205,220],[350,220],[350,245],[325,245],[325,265],[300,265],[300,245],[205,245],[205,265],[150,265],[150,200]], "closed": True, "color": "yellow", "width": 5, "duration_ms": 1800},
        {"primitive": "translate_object", "id": "key", "move_x": 75, "start_ms": 2500, "duration_ms": 1500},
        {"primitive": "rotate_object", "id": "key", "angle_deg": 90, "start_ms": 4500, "duration_ms": 1200}]},
    {"name": "Moving particles", "period": "explore", "audio_cue": "See the dots. They move and mix.", "render": [
        {"primitive": "particle_field", "count": 100, "speed": 38, "randomness": .8, "wind": [0,0], "color": "green"}]},
    {"name": "A quiet solid", "period": "association", "audio_cue": "These dots stay close. They wiggle in place.", "render": [
        {"primitive": "particle_field", "count": 80, "speed": 2, "randomness": 0, "wind": [0,0], "color": "green"}]},
    {"name": "A travelling wave", "period": "explore", "audio_cue": "See the wave. It goes up and down.", "render": [
        {"primitive": "wave", "id": "wave", "x": 80, "y": 240, "w": 480, "amplitude": 70, "cycles": 2, "speed": .25, "color": "green", "width": 4}]},
    {"name": "Two wings", "period": "explore", "audio_cue": "See the wings. They flap up and down.", "render": [
        {"primitive": "draw_path", "id": "wings", "points": [[160,150],[320,280],[480,150]], "color": "green", "width": 5},
        {"primitive": "flap", "id": "wings", "speed": .6, "amplitude": .8, "duration_ms": 14000}]},
    {"name": "A place for zero", "period": "introduction", "audio_cue": "This is zero. Zero means none.", "render": [
        {"primitive": "focus_text", "text": "0", "color": "ink"}]},
    {"name": "Time to wonder", "period": "explore", "audio_cue": "Let us rest. Take your time.", "render": [
        {"primitive": "audio_ring", "color": "green"}]},
]


def demo_payload(index):
    return {key: value for key, value in DEMOS[index % len(DEMOS)].items() if key != "name"}
