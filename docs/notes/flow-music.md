# Google Flow Music: how StudioWright drives it

Notes from StudioWright's own probes on flowmusic.app (October 2026). The spikes in
`spikes/music_*.py` reproduce each finding without spending credits unless stated.

## Shape of the app

Flow Music is an ongoing Producer chat (`kind: "main"`, `/session`) where style and lyrics
attach via modal dialogs (`+` → `Style`, `+` → `Lyrics`). The **Producer** agent uses
Lyria / audio tools (`lyria__generate_song`, `lyria__edit_song`, `audio__create_song`,
`audio__render_edit`, `audio__apply_effect`, `audio__split_stems`, `lyrics__register`, …).
Sign-in is separate from Flow's (`sw auth login --url https://www.flowmusic.app/`), and so
is the credit balance.

| Feature | Where in the UI | StudioWright |
| --- | --- | --- |
| New song / instrumental | `+` → Style & Lyrics → Send | `sw music create`, `music_generate` |
| Extend | song menu → Open in editor → Extend → Send | `sw music extend`, `music_edit` |
| Cover, Replace | song menu → Remix → Send | `sw music cover/replace`, `music_edit` |
| Variation | song menu → Open in editor → Make another take | `sw music variation`, `music_edit(mode="variation")` |
| Trim | song menu → Trim (slider dialog → Save trim) | `sw music trim`, `music_edit(mode="trim")` |
| Split stems | song menu → Split stems | `sw music stems`, `music_stems` |
| Download WAV / M4A / MP3 | song menu → Download | `sw music download`, `music_download` |
| Video templates (Modern, Player, Simple) | song menu → Create video | `sw music video`, `music_video` |
| AI music video | Producer conversation (song + subject image + style image) | `sw music chat`, `music_chat` |
| Producer chat (lyrics, ideas, remix my music, …) | chat box | `sw music chat`, `music_chat` |
| Upload your audio (max 40 MB) | chat "+" → Audio | `sw music upload`, `music_upload` |
| Cover art (upload or prompt) | panel → Details | `--cover`, `--cover-prompt` |
| Library, credits | Songs, account menu | `sw music list/credits`, `music_library` |

Not covered on purpose: playlists, spaces, projects, profile, publishing, sharing,
reporting, deleting, Turntable voting, likes, voice mode and microphone recording. They
organise or socialise songs rather than make them.

## Wire facts StudioWright reads (passively)

- `GET /__api/billing/credits` → `data.credits_remaining`; `GET /__api/billing/subscription`
  → `data.subscription_tier`. Both are fetched by the page on load. An in-page fetch of
  these fails because the app adds its own auth header, so StudioWright only reads them.
- `POST /__api/mono/conversation` (main chat, 2026-12-17), `POST /__api/mono/conversation/sends`,
  `POST /__api/mono/tool-call`, `POST /__api/producer/tool-call`, and `POST /__api/conversation`
  return `{"job_id", "conversation_id", …}`.
- Main chat uses a persistent SSE stream `GET /__api/mono/conversations/<id>/stream` (never
  closes on its own): `run_started {run_id, job_id}`, `part_finalized {run_id, part}`,
  `run_ended {run_id, outcome}`. `music/stream.py` copies it as it arrives. The page also
  fetches turn history via
  `GET /__api/mono/conversations/<id>?since=<msg_id>` once the turn finishes (`messages` list
  with `kind: "response"`, `parts` containing `text`, `tool-call`, `synthetic__suggest_actions`).
- Legacy sessions use `GET /__api/messages/<job>/stream?last_id=0` (SSE events ending with
  `final`).
- `GET /__api/audio-create-song-status/<op>` → `status` (`complete`), `clip_id`.
- `POST /__api/clips` → `{"clips": {id: record}}`; `GET /__api/clips/auth-user?…`
  → `{"clips": [record]}`. A record has `op_type` (e.g. `lyria__generate_song`,
  `create_song`, `audio__apply_effect`, `audio__render_edit`, `audio__split_stems`),
  `duration {status, value}`, `title`, `lyrics`, `wav_url`, `audio_url` (M4A), `image_url`,
  `video_url`, `created_at`.
- `wav_url` of edited songs can 404 for a while; the Download menu
  (`GET /__api/download/audio/<id>?format=wav|mp3|m4a`) converts on demand.
- Video templates: `POST /__api/video/clip` → `{"job_id": "<clip>:<hash>"}`, then
  `GET /__api/video/clip/<job>` → `{"status": "complete", "video_url"}` or
  `{"status": "failed"}`.
- Uploads: `POST /__api/producer/upload-audio` → `{"id"}` (the new song's id), then
  `…/upload-check-status` polls `status` (`pending` → `complete`) with `decision`/`reason`
  from a rights check.
- Cover prompts: `POST /__api/generate/image` → `{"image_id"}` after ~14 s.

## UI facts

- **Style & Lyrics dialogs (2026-12-17).** Opened from `+` (`button[aria-label='Add audio or image']`).
  In Style: textarea, model (`Lyria 4` default, `Lyria 3.5`), BPM popover,
  Duration popover (`0:30`–`5:00` presets or `input[aria-label='Song length']` slider,
  15-300 s in steps of 5),
  `input[aria-label='Seed']`. In Lyrics: `button[aria-label='Toggle instrumental mode']`
  switch + textarea. Both dialogs save on `button[data-sheet-primary-action]` (its
  `aria-label` flips from `Close` to `Done` when dirty; pressing `Escape` discards edits).
  Existing chips are cleared with `Remove style` / `Remove lyrics` before filling.
- **Title and cover art** are set on a finished song: song menu → Edit details (`Song name`,
  Upload / Generate, Save).
- **Lost Send.** Right after Remix opens the chat, the first press of Send can do nothing;
  the message then stays in the box.
- **Make another take** asks for the song's status once ("queued") and then only for the
  song, whose `op_id` names the operation.
- **Trim dialog.** Arrow keys move a handle by a fiftieth of the song, dragging by pixels. `[role='slider'][aria-label='Trim start']` and `Trim end` sliders +
  `button[aria-label='Save trim']`.
- The song page's own "…" menu is `main button[aria-haspopup='menu']`; the player bar's
  "More options for …" button sits outside `<main>` and belongs to whatever is playing.
- Radix submenus close when the pointer travels diagonally, so menus are walked with the
  keyboard (focus, ArrowRight, Enter).
- Edit mode: mode button (EXTEND / COVER / REPLACE), a SETTINGS popover with time fields
  (Extend from / until; Replace start / end), `textarea[aria-label='Instruction']`,
  Edit Lyrics dialog (full lyrics sheet, Done), Advanced → Seed, Details → title and cover.
- Variation and Split stems start at once from the menu; they do not open a panel.
- Uploading audio or images shows a one-time rights notice ("I agree"). StudioWright clicks
  it only when the user passes `--confirm-rights` / `confirm_rights`.
- A cover prompt closes its popover at once and draws in the background; the song must
  not be submitted until the preview image has loaded.
- Once, Generate opened a new session but sent nothing (no tool call, nothing spent).
  StudioWright now watches for the work-starting POST; without one within 45 s it
  presses Generate (or Send) once more, and other actions fail at once.
- Templates sometimes fail on Flow Music's side (seen for Player and Simple); another
  template or a retry usually works.

## Measured (warm tab, plan "plus")

| Action | Time | Credits |
| --- | --- | --- |
| New song (60 s) | 32-46 s | 5 |
| Extend / cover / replace | 38-49 s | 5 |
| Variation | 29 s | 5 |
| Trim | 20 s | 0 |
| Split stems (4 stems) | 51-64 s | 0 |
| Video template | 11-60 s | 0 |
| Chat turn (text only) | 14 s | 0 |
| Song made through chat | 37 s | 5 |
| Upload (30 s WAV) | 20 s | 0 |
| MP3 / converted WAV download | 11-13 s | 0 |
| Cover from a prompt | ~15 s | about 0.5 |

Audio is 48 kHz 16-bit stereo WAV. Lengths are 0:15-5:00 for new songs (`Lyria 4` default);
an extension can reach past that. The Producer sometimes returns two takes and asks which
is better ("No credits used"); StudioWright saves both.
