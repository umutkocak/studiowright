---
name: studiowright
description: Use when the user wants images or video clips made in Google Flow (Nano Banana images; Omni or Veo video), or songs, instrumentals, song edits (extend, cover, replace, variation, trim), stems, lyrics or music videos made in Google Flow Music, wants to reuse reference images or start/end frames, or wants existing Flow or Flow Music media downloaded. Explains the StudioWright MCP tools, their options, costs and pacing.
---

# StudioWright: Google Flow and Flow Music through the user's own Chrome

StudioWright drives Google Flow's and Google Flow Music's web UIs in the user's own signed-in Chrome. It spends the user's own subscriptions and credits. It is unofficial and not affiliated with Google.

## Before the first call

- Run `flow_status` once to see the default project, recent jobs and any cooldown. For music, `music_library` shows the credit balance and the newest songs (free).
- If there is no default Flow project, call `flow_create_project` with a short title, or ask the user for a project id from their Flow URL and call `flow_use_project`.
- If a tool says the profile is not signed in, tell the user to run `sw stop`, then `sw auth login` (Flow) or `sw auth login --url https://www.flowmusic.app/` (Flow Music) in a terminal and sign in by hand. Never ask for passwords.

## Images and video (Google Flow)

- Images: `flow_generate_image(prompt, model, aspect, count, refs, resolution, thinking)`.
  - The default is Nano Banana 2.1 at 16:9 and x1. Images cost no credits.
  - `nano-banana-3` is Flow's most precise model: `resolution` "1k" or "2k" (default 2k). `thinking` ("low", "medium", "high") works on 3 (default medium) and 2.1 (default high). `nano-banana-2-lite` has neither. `nano-banana-pro` leaves Flow on 22 December 2026 and is already missing on some accounts.
  - Aspects: 8:1, 4:1, 21:9, 16:9, 3:2, 4:3, 5:4, 1:1, 4:5, 3:4, 2:3, 9:16, 1:4, 1:8. Video takes 16:9 and 9:16 only.
  - `refs` takes local file paths or media ids. Local files are uploaded once and reused by content afterwards.
- Video: `flow_generate_video(prompt, model, mode, start, end, refs, aspect, resolution, duration, count, size, max_credits, dry_run)`.
  - Video costs credits. Use `dry_run=true` first to learn Flow's price for free, and pass `max_credits` so a call never spends more than agreed.
  - Omni 1.2 at 720p costs 3 credits a second up to 10 s and 6 a second beyond (8 s = 24); at 360p 1 a second (2 beyond 10 s). Veo Lite is 10 credits, 5 on an Ultra account (17 Dec 2026). Prices change; `dry_run=true` shows the account's current one for free and uploads nothing (frames and refs do not change it).
  - Confirm with the user before making several clips. `flow_credits` shows the balance (free).
  - `mode="frames"`: optional `start` and `end` frames (file or media id). With neither, it is text-to-video.
  - `mode="ingredients"`: `refs` are reference images.
  - Models: `omni-flash-1.2` (default) and `veo-lite`. `omni-flash` (Omni 1.1), `veo-fast` and `veo-quality` are inactive: Google withdrew them in December 2026 and StudioWright refuses them with the successor's name. Tell the user and offer `omni-flash-1.2`; it costs twice what Omni 1.1 did.
  - `resolution` (360p/720p) applies to Omni only. `duration`: Omni 1.2 any whole second from 3 to 15; Veo Lite 4, 6 or 8 where the account offers a choice, else 8.
- `size` downloads Flow's own other sizes: images `2K`, and `4K`/`8K` where the plan allows; clips `1080p` from a 720p clip, `720p` from a 360p clip, `270p` (GIF).
- `flow_options` lists every model and option.

## Music (Google Flow Music)

Flow Music has its own credit balance. Songs are referred to by the `id` values results return, a unique id prefix, a flowmusic.app song URL, or `"last"` for the newest song.

- New song: `music_generate(sound, lyrics, bpm, length, seed, model, title, cover_image, cover_prompt, audio_format)`.
  - `sound` describes style, instruments and mood. Leave `lyrics` empty for an instrumental; any language works.
  - `model` is "lyria-4" (default) or "lyria-3.5". `length` is "0:15"-"5:00" in steps of 5 s. The Producer sometimes returns two songs. `audio_format` is "wav" (48 kHz, default), "m4a" or "mp3".
- Change a song: `music_edit(song, mode, prompt, lyrics, start, end, ...)`.
  - `extend`: continue the song; `start` = where the extension begins, `end` = where the new song ends.
  - `cover`: the whole song in another style; `prompt` is required.
  - `replace`: regenerate `start`-`end`, described by `prompt` and/or new `lyrics` (the whole sheet).
  - `variation`: new takes with the same prompt and lyrics.
  - `trim`: cut to `start`-`end` (no generation, free).
- `music_stems(song)`: drums, bass, vocals and other as separate files (free).
- `music_video(song, template)`: a vertical MP4 over the cover art (`simple`, `modern`, `player`; free). If one template fails, try another.
- `music_download(songs, audio_format)`: existing songs again, any format.
- `music_chat(message, session, audio, images, confirm_rights)`: the Producer agent can write or edit lyrics, plan a song, remix uploaded audio, or make an AI music video. Without `session` it continues the account's one ongoing main chat; pass a `session` for another one. Chatting is free; songs it makes cost credits, and AI music videos can be expensive, so ask the user first.
- `music_upload(file, confirm_rights)`: the user's own audio becomes a private song that `music_edit` and `music_stems` accept.
- **Rights:** Flow Music asks the user to confirm they have the rights to uploaded audio and images. Set `confirm_rights=true` only after the user has said so. Never decide it yourself.
- **Costs:** about 5 credits per new song, extension, cover, replacement or variation, and about 30-50 s each. Ask before making many.

## Results

Each result returns `files` (saved local paths) and `job_id`; Flow results add `media_ids`, music results add `songs` (with ids).

- Reuse a `media_id` as a later `ref`, `start` or `end` instead of re-uploading the file, and a song `id` for later music calls.
- `flow_list_media(project, limit)` lists what a project holds, newest first (media id, kind, title); `flow_download(media_ids=[...])` fetches any of it, e.g. an image that finished after a failed call.
- A result note "recovered from the project grid" means Flow's reply was lost and the new image was found in the project instead; the image is fine.
- To show an image to the user, read the saved file.

## When a call fails

Every error says whether credits were spent (`charged`: no, maybe, yes) and what to do (`next_step`):

- `recover`: the media were made, or may have been. Call `flow_recover(job_id)`; it fetches them without generating (or paying) again. Never repeat the generation first.
- `wait`: Flow asked for a break ("unusual activity"). Tell the user, wait `retry_after_s` and do not try before. Asking again early makes it worse.
- `fix_input`: the prompt, file or option was refused, or the clip costs more than `max_credits`. Change it; do not resend it unchanged.
- `other_model`: the model's daily quota is used up. Offer another model or tomorrow.
- `sign_in`: the user has to run `sw stop` and `sw auth login` in a terminal.
- `report`: Google moved something. Run `flow_doctor()` (free) and tell the user what it names; it also says when a newer StudioWright is out.
- `retry`: once is fine.

A failed job leaves a screenshot path in the error; mention it.

## Timing, pacing, disk

- **Timing:** an image takes about 20-30 s, a clip about 30-60 s, a song about 40-50 s. Run calls one after another; they are queued and paced per profile anyway.
- **Pacing:** leave it as it is. Measured over 9,000 jobs, a slower pace did not lower refusals. `flow_pace()` shows the pace and any cooldown.
- **Many jobs:** write a batch file and run `sw run FILE` in a terminal. It resumes, chains results, waits through cooldowns and fetches paid clips that were not delivered.
- **Disk:** `download=false` leaves results in Flow until `flow_download` gets them, useful for drafts. `sw clean` in a terminal frees leftovers and caches.
- **No spending:** if the user wants a guarantee, the server can run as `sw mcp --no-spend`.
