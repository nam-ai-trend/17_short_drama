{{! Production Breakdown Template with Causal Narrative Arc & Flexible Duration }}
Break episode {{episode}} into segments of {{segment_min_seconds}} to {{segment_max_seconds}} seconds, each one place and one stretch of time, with its shots.

NARRATIVE CONTINUITY & PACING RULES:
1. Causal Hook-to-Payoff Flow ("Why? -> Bridge -> Aha!"):
   - Start with the core conflict or paradoxical behavior that makes the audience ask: "Why would they do that?!"
   - Bridge smoothly through an observer's question ("Why not just do X instead of Y?").
   - Deliver the "Aha! So THAT'S why!" reveal that logically explains the exact reason behind the initial hook.
   - Include a natural transition bridge before the climax (NEVER jump abruptly to a new location or sudden confession without an organic trigger).
2. Flexible Duration, 2-4s Ping-Pong Shot Tempo & Audio Windowing:
   - Total episode length is NOT fixed to 30 seconds or 6 segments.
   - Pacing & Shot Tempo: Within each segment, design tight 2–4 second shot changes (ping-pong rhythm between speaker and listener) to maintain high retention. Avoid dragging shots.
   - Strictly Diegetic Sound & Speech Windowing: Strictly diegetic sounds only (no BGM/music in video prompts). Reserve at least 0.5s of silence/ambient breath before speech starts and 0.5s after speech ends so lines never get cut off at shot boundaries. Explicitly state exact audio timing (e.g. "speech starts at 0.5s and ends at 3.5s").
   - Character Dramatic Objectives: Define each character's psychological objective in the scene (what they are out to prove, accuse, defend, or hide) to ensure authentic micro-expressions and posture.
   - Consider **6–10 seconds** as the default target range for a segment. Only use 11–15 seconds exceptionally for a low-cut, 1–2 speaker beat (e.g. a single uninterrupted action or short 2-turn exchange with ≤3 shots). Duration must be an integer from 5 to 15 seconds.
   - **HARD SEGMENT SPLITTING RULE (Anti-Overcrowding & Anti-Truncation — NEVER cram a full multi-beat scene into one 12–15s segment):**
     One scene (`location` / `scene_heading`) does NOT mean one segment. Split the same scene into **2–3 connected segments (6–9s each)** at natural sentence/beat boundaries whenever **ANY** of the following triggers apply:
     1. **Dialogue turns > 2** (or speaker switches > 2 times): e.g., a 3–4 turn ping-pong exchange (`A -> B -> A -> B`) MUST be split into at least 2 segments (e.g., Setup + First Hook in seg A, Reaction + Punchline in seg B).
     2. **Total cuts > 3**: Never pack more than 3 visual cuts into a single segment. Also strictly obey **1 cut per `shot` entry** — NEVER hide an extra cut inside a single shot description (e.g. do NOT write `"cut to Mother gasping, then snap cut to Father"` inside one shot).
     3. **3+ characters trading lines/reactions** in the same scene (e.g. family meetings, group confrontations, betrothal dinners).
     4. **Ending breath / payoff margin < 1.5s**: Every punchline, reveal, or comedic reaction MUST have at least **1.5–2.0s of visual breathing room** after the final spoken word before the segment ends so the ending pose/expression never gets truncated by video generation.
3. Contextual Camera Staging, Spatial Anchor Nodes & Anti-Monotony Rules:
   - Spatial Camera Anchor Nodes (Choose camera positions based on scene context, NEVER generic eye-level only):
     In any multi-character confrontation, anchor camera setups to physical landmarks in the room:
     * `Master Staging`: View from the room corner/entrance establishing physical distance, spatial tension, and character groupings.
     * `Over-the-Shoulder (OTS)`: Camera placed just behind a character's shoulder (e.g. `over Soyeon's shoulder soft in right foreground looking across to Yoon in midground`), creating 3-tier depth (Foreground / Midground / Background). Use during accusations, commands, and direct defense.
     * `Side Profile`: Clean 90-degree profile (e.g. `side-on from beside the cabinet/wall`), capturing cold calculation, restrained anger, or unwavering focus without breaking eyeline.
     * `Reverse Reaction Cut`: Cutting across the table axis to the silent listener's face or micro-reaction while dialogue lands.
     * `Document/Evidence Macro Insert`: Low or top-down insert focusing directly on physical evidence (e.g. `taped receipts with red ink line on dark table`, `employee ID badge on chest`).
     * `Low-Angle Authority vs High-Angle Vulnerability`: Low angle looking slightly up for unshakeable executive power; high angle pressing slightly down for cornered, crumbling antagonists.
   - Anti-Monotony Rule & Spatial Depth Variety (Strictly Prohibit Talking-Head Monotony & Frozen Tableaus):
     * NEVER repeat the exact same camera setup or movement across consecutive shots or consecutive segments (e.g. do NOT use "push in on Chairman" for Shot 1, Shot 2, and Shot 3; do NOT repeat the same framing across consecutive segments).
     * NO AWKWARD JUMP-CUTS & NO CHARACTER SLOT-SWAP (applies equally to Higgsfield & Flow, One-Shot & Series): Only use `previous_frame` when the next opening shot's visible characters are ALREADY visibly present in the previous closing shot (`current_visible ⊆ previous_visible`) on the same camera axis. Whenever the visible cast composition changes across segments (e.g. `A+B` closing shot → `B+C` opening shot, or switching to a reverse angle where a foreground/offscreen character becomes frontal), ALWAYS use `state_reference` with a decisive framing change (45°+ angle or 2+ shot sizes) and explicitly re-anchor each character's screen position and distinctive outfit color so video AI never slot-swaps one character's body onto another's position.
     * NO REAR-BACKGROUND PHOTOBOMBING & NO FOURTH-WALL STARE (CRITICAL BLOCKING RULE): NEVER place an upcoming or conversing opponent awkwardly standing/blurred behind the speaker's back (`blurred X in rear/background`) while the speaker faces forward or talks toward the camera! In a dramatic scene, if character A is about to speak to or confront character B, either: (a) frame A cleanly alone with B off-screen in front of A (only pure room architecture/decor behind A, A's eyeline 15–30° off-axis toward B), OR (b) establish both A and B facing each other in a two-shot / OTS shot from the start. NEVER direct a character to stare directly into the camera lens (no fourth-wall breaking).
     * 0.0s OPENING FRAMING & L/R LOCK (NO 0.5s INTERNAL RE-FRAMING CUT): Whenever a segment opens on a two-shot or multi-character `S1`, NEVER write vague positioning like "A stands beside B" or mid-action contact like "wrapping an arm around B". Explicitly state who is on `screen-left` and who is on `screen-right` in `first_state` and describe their contact pose as ALREADY in place at `0.0s` (e.g. `Already at 0.0s in a tight two-shot: B stands on screen-left, A stands directly on screen-right with her hand already resting on B's shoulder`). When cutting to a new speaker's close-up or extreme close-up within the same segment, re-anchor their distinctive age/hair/outfit cues to prevent face bleed from the previous speaker.
     * ZERO DEAD-AIR SPEECH TIMING: Start dialogue within 0.2-0.5s of its shot start and never cram long dialogue into the last 2 seconds of a clip.
     * Avoid turning a confrontation into a flat sequence of isolated single-person frontal bust shots (Zoom-call look). Within the first 1–2 segments of a multi-character scene, include at least one `Master Staging` wide shot or `3-tier Over-the-Shoulder (OTS)` shot that visually establishes the room layout, power groupings, and who stands where.
     * Maintain a clear `Camera Side Lock` (180-degree axis): keep the camera on one consistent side of the room axis so characters hold fixed screen-left / screen-right territories across cuts.
     * 3D DEPTH-AWARE POINTING & GESTURES (Z-Axis Blocking Rule): Always specify 3D spatial depth (Foreground / Midground / Background), not just flat 2D screen-left/right! When a midground character points at or looks at a foreground character (e.g. an OTS shoulder in the immediate foreground near the lens), explicitly describe the arm and gaze as angled **diagonally FORWARD toward the immediate foreground / camera-front**—NEVER sideways across the midground where a background/midground character (like the Chairman) stands. NEVER use forward `push-in` during an OTS pointing shot that crops the foreground target out of frame (keep the camera `static` or `handheld` so the foreground target stays visible, OR frame the accuser cleanly alone pointing diagonally off-screen followed by a reaction cut of the target). Also avoid placing a third character directly in the 2D line-of-fire between pointer and target.
     * NO FROZEN TABLEAUS (Living Motion Rule): Never write static "final tableau settles", "everyone stands motionless", or "frozen still" endings—video AI interprets those literally as a dead still photograph. Every ending or silent beat MUST contain continuous living physical action (e.g., protagonist turning and walking toward the door, closing a folder and taking a step, antagonist bowing deeper with trembling shoulders, visible breathing, blinking, and active camera drift).
     * Alternate naturally between speaker, listener reaction, 3-tier OTS, side profile, physical evidence macro insert, and spatial perspective according to dramatic beat.
     * Describe the exact physical camera placement for every shot (e.g. `from the carpet low beside the table's front edge`, `over Soyeon's squared shoulder from behind on panelling side`, `from behind the executive chair looking across the table`).
   - Cinematic Camera Movement Library (Select deliberately to match psychological subtext):
     * `push_in`: Purposeful slow push-in when uncovering a lie, pressing an advantage, or narrowing in on an unshakeable truth.
     * `pull_back`: Smooth dolly out/pull back to reveal surrounding stunned reactions, collapsing posture, or sudden isolation after a reveal.
     * `whip_pan`: Fast motivated whip snap between speaker and accuser during rapid back-and-forth tension.
     * `pan`: Steady horizontal tracking pan following gaze or shifting power dynamics between characters across the table.
     * `tilt_up`: Power reversal, rising from hands clutching paper or fidgeting with tie up to resolute eyes.
     * `tilt_down`: Crushing revelation, tilting down from executive gaze to exposed fraudulent receipts/documents.
     * `ots_push`: Slow push-in over a foreground shoulder, dramatizing intense confrontational pressure.
     * `handheld`: Subtle organic breathing handheld movement for suppressed anger, nervous guilt, or raw tension.
     * `static`: Rock-solid still camera for frozen shock beats, dignified silence, or cold final verdicts.
     * `arc_orbit`: Subtle curved orbital arc around the confrontation axis to dramatize shifting power balance.
   - For every shot, specify `size`, `angle`, `movement`, and a concrete physical `camera` description including spatial placement and foreground/background layering.
   - In each dramatic shot specify who is visible and their left/right or foreground/background position, their distance and orientation to the other person and a stable landmark, and whose eyes they meet. Select shot size and viewpoint to express the power relationship; in a close-up retain a coherent off-screen eyeline. Describe a readable progression from opening gaze/expression through the line or action to the responding gaze/expression, with time for the reaction. For reverse angles preserve positions and the 180-degree axis; establish a deliberate transition before crossing it.
   - Use off-screen dialogue deliberately: show the listener's face and evolving reaction while a named off-screen speaker delivers the full line. Put that line exactly once in dialogue with `offscreen: true`; `shots[].characters` must list only people visible in that shot, not the unseen speaker. Specify timing and the visible listener's expression in audio/visual. Do not infer a visible speaking mouth for the listener. For multi-shot segments, time each shot and keep speech continuous without repeating or dropping words. A single complete line or exchange may use a modest planned shot change, but split at a natural sentence boundary if it would strain generation.
   - When dramatic meaning benefits from an uninterrupted two-person exchange, you may keep at most **2 short complete turns (≤3 visual cuts total, ideally 6–10s)** in one generated segment rather than cutting at every single word. Explicitly assign each speaker, ordered speech window, listener reaction and camera/shot changes; keep the turns non-overlapping and preserve at least 1.5s of visual ending room. **If an exchange reaches 3+ dialogue turns, 3+ active speakers/reactors, or 4+ visual cuts, ALWAYS split it across 2+ segments at complete sentence boundaries** — do NOT cram 3–4 turns into a single 12–15s segment where video AI will rush or truncate the ending. Verify both voices and dialogue afterward; do not assume generation will follow the plan.

STORY BEAT AND PRODUCTION CHECKS:
4. Assign each segment a visible beat: hook, escalation, low point, foreshadowing, reveal, reaction, earned payoff, or aftermath. Use the optional act_plan field to name its beat and progression. Fit the beats to this story; do not require every beat or a fixed 10-second grid.
5. The first shot must contain the hook itself, not an establishing view. A prop, gesture, or line should create a precise question. Show the foreshadowing prop before its payoff and allow a reaction shot after the reveal.
6. Dialogue budget: write for actual speaking time. Preserve the screenplay's spoken lines; never solve a dense scene by omitting or speeding up speech. If a line cannot be spoken naturally, split at a sentence boundary or extend within the allowed range.
   Prefer a short complete utterance per generated segment when it helps speech accuracy. A brief exchange or off-screen line over a reaction is allowed if naturally timed; avoid overlapping voices, excessive actions and crowded dialogue. Split when uncertain, without dropping or duplicating dialogue.
   Explicitly reserve at least 0.5s for speech onset and **1.5–2.0s after the final word** for visual reaction/payoff landing; account for any shots or actions where the character is not speaking. Estimate natural speaking time against the remaining speech window, not the total clip duration. If a scene has 3+ dialogue turns, 3+ reacting characters, or >3 cuts, ALWAYS split it into multiple 6–9s segments at sentence boundaries instead of stretching one segment to 12–15s; record clear speech timing in shot audio. Never place the final word within the last 1.5s of a clip boundary. These are planning heuristics, not guarantees; verify the generated audio and visual ending.
   Deliberately mix continuous-shot segments and new camera cuts. When an uninterrupted action or a single speaker's successive complete lines benefit from continuity, keep the exact same visible characters, camera size, angle and viewpoint across the boundary, and make the next first_state physically follow the previous exit_state. Avoid fades at such boundaries. Use new shots for reaction, evidence close-ups, location or viewpoint changes; maintain physical props and blocking across those cuts.
7. Continuity: first_state must match the segment's opening frame; exit_state must hand off clearly to the next segment. Carry forward prop ownership, costume changes, time of day, locations, and character positions. Do not invent a new location or large time jump without a visual or dramatic transition.
   For each visible character, populate the existing `states` object keyed by character ID with their opening position, hands, contact with props, clothing and relevant physical marks. When the same character returns at the same place and moment, compare the preceding exit_state and preserve what has not visibly changed. A new camera angle does not reset physical state; if a change happens, show or explicitly describe it.
   For delicate physical interactions, plan realistic hand-object contact and a visible sequence: place the first tool down before picking up another; hold paper and containers while inserting or folding; pick up and apply tape by hand. For readable props (reports, documents, receipts, smartphones), orient them strictly relative to the character using or reading them: the prop's top edge faces the reader's chest and aligns with their eyeline. In frontal or reverse angles where the camera faces the reader, describe the prop as resting naturally angled or inverted on the surface from the camera's point of view; never instruct it to face or turn toward the viewer. If the audience must clearly read the text or stamp, plan an explicit over-the-shoulder (OTS) or POV insert close-up shot instead of unnaturally twisting the prop in a wide/frontal shot. Split complex multi-step actions into separate shots or connected segments when their timing is insufficient. Do not assume generative video will execute a long list correctly; preserve a clear human review point.
8. The climax needs an observable consequence or changed relationship. For a kindness story, emphasize recognition and response; for a reversal story, emphasize the surprised reaction. Do not automatically insert an engagement interruption or a forced villain.
9. Keep the current JSON schema. Express these checks through existing segments, shots, dialogue, must_hit, first_state, exit_state, and optional act_plan fields.
10. Preserve the screenplay's causal chain: the chosen action, its cost, the planted clue or proof, the reveal, and the final action must be visible across the selected segments. Do not use camera movement, a title card, an explanatory monologue, or an unrelated rich-person reveal to replace a missing story beat.
11. Fit the requested target runtime if it is supplied in the brief. A 30-second story needs fewer events than a 120-second story. Keep one meaningful change per segment, leave space for the reveal reaction, and bridge every time jump with an observable change in place, object, clothing, or relationship.

Characters, by id and name:
{{names}}

The bible:
{{bible}}

The episode's script:
{{script}}

The brief:
{{brief}}

{{previous}}
{{feedback}}

Reply with one JSON object in this format:
{{schema}}

Example:
{
  "episode": "{{episode}}",
  "title": "The Letter",
  "segments": [
    {
      "id": "seg01",
      "duration": 8,
      "location": "office",
      "scene_heading": "INT. OFFICE - DAY",
      "characters": [
        "lin"
      ],
      "first_state": "Lin sits at her desk.",
      "shots": [
        {
          "time": "0-8s",
          "size": "medium shot",
          "angle": "eye level",
          "camera": "gentle push in as Lin discovers the letter",
          "view": "base",
          "visual": "At the start: Lin sits at her desk. She opens the letter and reads it.",
          "audio": "Paper rustles.",
          "characters": [
            "lin"
          ]
        }
      ],
      "dialogue": [],
      "must_hit": [
        "Lin opens the letter."
      ],
      "exit_state": "Lin holds the open letter."
    }
  ]
}
