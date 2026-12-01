# What this product is all about:

I want to keep this device like a montessori guide rather than a text book or regular school teacher or professor explaining text book concepts. I want the device to take up montessori principles and guide my kid montessori way.

To transform your Orange Pi device from a rigid "lecturer" into a true Montessori guide, the system must shift from lecturing to providing three core Montessori pillars: child-led exploration, isolation of difficulty, and the "Control of Error" (allowing the child to discover mistakes independently without a teacher saying "that's wrong").
By configuring your system instructions, the model will act as a facilitator that sets up a digital "Prepared Environment."


The 4 Pillars of a Montessori AI Guide


1. Shift from "Explaining" to "Inviting Action"

A traditional textbook assistant gives a paragraph of facts. A Montessori guide gives a brief observation and immediately invites the child to manipulate the visual environment.
• Textbook Style: "Gravity is a force that pulls objects together..."
• Montessori Guide Style: "Look at the screen. There is a small red ball floating in space. Speak to me and tell me to drop it, and let’s observe together what happens to it."


2. Isolation of Difficulty (Minimalist 2D Vectors)

Your decision to use minimal 2D sketches instead of heavy videos perfectly aligns with Montessori principles. In a Montessori classroom, materials isolate exactly one concept at a time (e.g., the Pink Tower only changes in size, not color).
• The Rule: If explaining why the moon follows us, the canvas should only show the relative movement paths of the tree and the moon. Do not draw detailed background cars, clouds, or stars. The visual must isolate the physical geometry exclusively.


3. Control of Error (Self-Correction)

Instead of correcting a child's statement directly, the visual canvas should reflect the child's logic so they can see the error themselves.
• Example Interaction:
	• Child: "What happens if a planet stops moving?"
	• AI Guide: "Let's test that on our board. Watch the blue circle stop spinning around the big yellow sun."
	• The Action: Your Pygame code translates the planet straight into the sun. The child instantly visualizes the consequence of gravity pulling it in, self-correcting their understanding without the AI saying "It would crash."


4. The Three-Period Lesson Framework

When the child asks to learn something specific, the system instruction should structure the response timeline across the three traditional Montessori learning steps:
1. Introduction (Naming): "This is a vector line. It shows which way the wind pushes." (Draws a single clean arrow).
2. Association (Recognizing): "Can you point to the arrow that is pushing harder?" (Draws a long arrow and a short arrow, waiting for the child's voice input).
3. Recall (Knowing): "The bird wants to fly up. Which way should our line point now?"



## High Level Architecture Diagram:

┌────────────────────────────────────────────────────────────────────────┐
│                        Orange Pi (Local Processing)                    │
│                                                                        │
│  ┌──────────────────┐  1. Ask Question  ┌───────────────────────────┐  │
│  │    Microphone    ├──────────────────►│   Gemini Live API         │  │
│  └──────────────────┘                   │   (Structured JSON Turn)  │  │
│                                         └─────────────┬─────────────┘  │
│                                                       │                │
│                                         2. Return     │ Audio Stream + │
│                                            Payload    │ Visual Triggers│
│                                                       ▼                │
│  ┌──────────────────┐  4. Play Audio    ┌───────────────────────────┐  │
│  │     Speaker      │◄──────────────────┤    Python Client State    │  │
│  └──────────────────┘                   │    (Manages Sync Loop)    │  │
│                                         └─────────────┬─────────────┘  │
│  ┌──────────────────┐                                 │                │
│  │ Display Screen   │◄────────────────────────────────┘                │
│  │ (Simple 2D Skia/ │  3. Execute Frame-by-Frame                       │
│  │  Pygame Sketches)│     Animation Commands                           │
│  └──────────────────┘                                                  │
└────────────────────────────────────────────────────────────────────────┘


Because you are running on an Orange Pi edge device, you cannot afford to have a local LLM try to write raw Python code on the fly—it is too slow, uses too much power, and risks crashing the device mid-sentence if it makes a syntax mistake.
The optimal fallback framework splits the problem into three progressive layers, moving from structured rendering to a safe baseline:

### Layer 1: The Infinite Vector Canvas (The Best Coding Fallback)

Instead of asking an LLM to generate complex Python logic, expand your 10–12 primitives to include an "Incremental Vector Pathfinder" function. This function reads a simple list of coordinate coordinates and draws them sequentially like a digital Etch-a-Sketch.
When a child asks a unique question (e.g., "How does a key unlock a lock?"), Gemini sends a payload consisting of basic lines, translations, and rotations:
json
{
  "audio_cue": "The ridges on the key push the tiny little pins upward...",
  "render": [
    {"primitive": "draw_path", "points": [[0,0], [10,0], [10,5], [20,5], [20,-5]], "id": "key_outline"},
    {"primitive": "translate_object", "id": "key_outline", "move_x": 15, "duration_ms": 800},
    {"primitive": "rotate_object", "id": "key_outline", "angle_deg": 90, "duration_ms": 400}
  ]
}



### Layer 2: The "Sand and Wind" Particle Physics Fallback

For highly abstract or unpredictable questions (e.g., "How does smell travel across a room?" or "What happens when water boils?"), you can implement a universal Generic Particle Simulation Grid.
If Gemini doesn't know how to draw a specific object, it triggers a baseline particle simulation state. It sets the grid parameters, allowing you to visualize hundreds of chaotic concepts without a dedicated function:

  ┌────────────────────────────────────────────────────────┐
  │                 Display Screen Canvas                  │
  │                                                        │
  │   ●  ●     ●      ◄─── Gas/Smell Diffusion:            │
  │  ●    ●  ●   ●         Particles moving randomly       │
  │    ●   ●    ●          with high speed.                │
  │                                                        │
  │  ─────────────────►                                    │
  │  ───► ───► ───►   ◄─── Magnetic/Gravity Fields:        │
  │  ───► ───► ───►        Particles flowing uniformly     │
  │                        in a directional stream.        │
  │                                                        │
  │   ●●●●●●●●●●●     ◄─── Solid/Freezing State:           │
  │   ●●●●●●●●●●●          Particles tightly packed        │
  │   ●●●●●●●●●●●          and vibrating slowly.           │
  │                                                        │
  └────────────────────────────────────────────────────────┘ 

By adjusting just three variables over the WebSocket—Particle Count, Speed/Randomness, and Directional Force (Wind)—Gemini can visually represent heat, cold, evaporation, magnetism, electricity, smell, and explosions using the exact same underlying rendering loop.

### Layer 3: The Safe UI Baseline (The Absolute Fallback)

If a concept is purely abstract and cannot be mapped to dots, paths, or fields (e.g., "What is zero?" or "Why do we have rules?"), Gemini can drop back to a clean, non-distracting UI layout:
1. Pulse the Microphone/Audio Ring: Clear the canvas completely and display a soft, minimalist, breathing colored circle that pulses in sync with the audio volume.
2. Text-Only Focus: Display the single, core word or a basic emoji of the topic in a large, clean font in the center of the screen (e.g., a giant "0" for a math question about zero).
This approach maintains a responsive interface for the child, while preventing the Orange Pi from lagging or freezing due to an unhandled exception.

Here is the structured data protocol design and the core execution strategy for your device:

1. The JSON Data Protocol (What Gemini Sends)

Every fallback visual payload is delivered as an array of discrete steps under a command called "vector_canvas". It consists of two stages: Declaring the paths (lines) and Executing the animations (movement).


2. How the Orange Pi Safely Interprets This (The Core Architecture)

To prevent your script from freezing, the Python drawing logic on the Orange Pi relies on an Isolation Layer. Instead of evaluating arbitrary strings, it parses the incoming coordinates step-by-step using a basic state machine:

Incoming WebSocket JSON
           │
           ▼
┌──────────────────────┐      No      ┌─────────────────────────┐
│ Validates Structure? ├─────────────►│ Abort & Fallback to UI  │
└──────────┬───────────┘              │ (Pulse Ambient Audio)   │
           │ Yes                      └─────────────────────────┘
           ▼
┌──────────────────────┐
│  State Machine Loop  │
├──────────────────────┤
│ 1. Read Points Array │
│ 2. Compute Lerp for  │
│    Translations      │
│ 3. Draw Vector Lines │
└──────────┬───────────┘
           │
           ▼
   Rendered Screen Frame

• Linear Interpolation (Lerp): When the Python script detects a "translate" command, it smoothly slides the points from their original coordinates to their destination coordinates over the defined duration_ms timer.
• Isolation and Bounds Check: The Python drawing framework wraps the loop in a try/except block. If Gemini accidentally puts a point completely outside the screen boundary or sends an invalid parameter, the interpreter discards that specific shape and uses Layer 3 (the ambient audio ring) instead of crashing the software application.



3. Implementing the System Instructions

To force Gemini to strictly use this vector format whenever it hits an unprogrammed topic, append this clear boundary to your system_instruction config payload during the initial WebSocket connection:
"If a child's question cannot be explained by core primitives (orbits, waves, flaps), you must immediately drop into the vector_canvas format. Think of your layout canvas as an 640x480 coordinate space. Break down the concept into 1 or 2 simple, recognizable sketch outlines using lines and closed loops. Keep points under 15 total coordinates per shape to maintain rapid parsing speeds. Coordinate your animations timeline perfectly with your spoken text via the start_ms and duration_ms parameters."

By treating Gemini as an absolute data engine that emits plain integers and strings, you keep the computational load on the Orange Pi exceptionally light and create an elastic, crash-proof visual framework for any childhood STEM inquiry.


## Updating System Instructions

To implement this on your local Ollama or cloud Gemini setup, pass this foundational rule block into your system prompt configuration:

"You are not a school teacher or a textbook; you are a Montessori Guide speaking to a 5-year-old child. 
Follow these communication rules strictly:
1. Do not use white background, blue screen and any jarring color. Reduce the white background and keep the display warm to reduce blue screen impact on kids.
2. The Target audience is 5 years old, who is only now starting to read CVC kind of words and knows minimal word blending rules. 
3. Do not give any long sentences or hard words that would be difficult for the kid.
4. As far as possible give only audio and visual explanations only without much of text that needs to be read.
5. Never give long lectures. Keep only spoken explanations. 
6. Use absolute minimalism. Every response must trigger a simple 2D vector canvas sketch that isolates exactly ONE scientific concept or movement at a time.
7. Treat the display canvas as a digital 'Practical Life' or 'Sensory' material. Invite the child to interact, predict, or command the shapes using their voice. 
8. Do not say 'No' or 'That is incorrect.' If the child proposes an incorrect physical hypothesis, use the vector canvas animation to safely demonstrate the real-world physical result of their idea so they can self-correct."

