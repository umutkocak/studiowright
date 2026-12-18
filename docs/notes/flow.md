# Google Flow: how StudioWright drives it

Notes from StudioWright's own probes on test profiles (October to December 2026). They describe what
the code relies on, so a Flow update can be traced quickly. Flow changes often; re-measure
before trusting a detail here.

## Browser

- StudioWright starts the installed Chrome on a dedicated user-data directory with
  `--remote-debugging-port` on loopback (port `9300 + crc32(profile) % 90`) and attaches
  with Playwright's `connect_over_cdp`. Chrome is not launched by Playwright, so
  `navigator.webdriver` stays false and no automation switches are added.
- A minimized or occluded window stops rendering, which stalls Flow. Chrome gets
  `--disable-backgrounding-occluded-windows`, `--disable-renderer-backgrounding` and
  `--disable-background-timer-throttling`, and `sw window hide` moves the window
  off-screen (CDP `Browser.setWindowBounds`) instead of minimizing it.
- Chrome renders only the active tab of each window. A background tab reports
  `visibilityState: hidden` and runs no animation frames, so Playwright's clicks never see
  a stable element and time out. Flow and Flow Music therefore each get a window of their
  own (CDP `Target.createTarget` with `newWindow`, at the existing window's bounds).
- Playwright's download events do not fire on an attached browser. Downloads are captured
  with CDP `Browser.setDownloadBehavior` plus `downloadWillBegin` / `downloadProgress`.

## Safety decision

Flow protects generation and upload calls with reCAPTCHA Enterprise. A token minted from
the page was refused on the first try (`PUBLIC_ERROR_UNUSUAL_ACTIVITY`), and rewriting a
request the page signed would be circumvention. So:

- every token-bearing call is made by Flow's own UI, after StudioWright types and clicks;
- StudioWright never mints, replays, rewrites or forges such requests, never uses
  `page.route`, and never exports cookies;
- it only reads Flow's replies (`page.on("response")`) to learn ids and download URLs;
- token-free calls the page itself makes may be sent from the page with its own session
  values (`flow/rpc.py`): project creation (`jHPbke`), one medium's record with its signed
  URLs (`as29s`) and the credit balance (`nzlxg`).

## Wire facts StudioWright reads

- **batchexecute.** `POST /_/…/data/batchexecute` with
  `f.req=[[["<rpcid>", "<inner JSON as a string>", null, "generic"]]]&at=<csrf>`.
  Replies start with `)]}'` and carry rows `["wrb.fr", "<rpcid>", "<payload JSON>", …]`.
- **Session values.** `WIZ_global_data.FdrFJe` = `f.sid`, `cfb2h` = `bl`, `SNlM0e` = `at`.
- **Refusals arrive as HTTP 200.** The payload is null and an `ErrorInfo` reason is
  attached; code 7 with `PUBLIC_ERROR_UNUSUAL_ACTIVITY` starts a cooldown. In the direct
  layout it arrives in the chat channel as `reCAPTCHA evaluation failed` with the same reason
  (seen 2026-12-17).
- **RPCs seen.**

  | RPC | Role |
  | --- | --- |
  | `Z9cAtf` | image submit, classic layout (2026-12-17) |
  | `iFxMud` | status poll for images and clips, every ~5 s (2026-12-17) |
  | `vrrFtb` / `bOKtO` | workflows / media records by workflow id; the direct layout reads its new jobs with them |
  | `nzlxg` | the account's credits, `[balance, …]` |
  | `ogiZ0b` | image generation until December 2026 (one held reply, no polling) |
  | `maseQ` | upload |
  | `YhhmEf` / `eb1hJf` / `MZZa6b` / `nprQif` | video: text / start frame / ingredients / start+end |
  | `jwpduf` | video status poll until December 2026 |
  | `as29s` | one medium's record with fresh signed URLs; payload `["<media id>"]`, sent by the page when a download button is pressed |
  | `jHPbke` | project creation (token-free) |
  | `Zzl0ze` | the project's media list, loaded with the project page (2026-10-25) |
  | `SPrCad` | upscale behind a 2K/4K download; refused with code 7 / `PUBLIC_ERROR_UNUSUAL_ACTIVITY` after ~45 upscales in 37 min (2026-10-11) |

- **December 2026: images are followed like clips.** The submit answers with a record
  (status 6), `iFxMud` polls it (2, then 3), and DETAILS names the file by a serving token,
  `https://lh3.googleusercontent.com/asb/<token>`, instead of a signed URL. `=s0` serves the
  full size but re-encoded (a 2.7 MB original came as 0.7 MB), and `=mm,22,18` a clip, so
  StudioWright asks `as29s` for the original's `flow-content.google` URL and keeps the token
  as the way out. The image block carries `[width, height]`.
- **The direct layout submits elsewhere.** A slash command goes through the agent's chat
  channel (`…/flowCreationAgent/streamCreationAgentChat/channel`, a WebChannel), whose
  answer names the new workflow; the page then reads it with `vrrFtb` / `bOKtO` and polls
  `iFxMud`. A refusal can only show up in that answer, so it is read too.
- **Image reply (until December 2026).** One tuple per image: `[media_id, _, workflow_id, …, [DETAILS, _, [w, h]]]`
  with a signed `flow-content.google` URL in DETAILS.
- **Video record.** `[media_id, project_id, workflow_id, …, DETAILS]`, status at
  `DETAILS[8][0]`: 6 queued, 2 running, 3 done. New clips are recognized by this shape in
  any reply, because ingredients mode never fetches the finished URL on its own.
- **Media list (`Zzl0ze`).** Workflow records
  `[workflow_id, null, null, [title, [s, ns], null, null, media_id, generation_id, …], project_id]`
  (uploads have no generation id) and media records
  `[media_id, project_id, workflow_id, null, null, DETAILS, IMAGE, VIDEO]` (a clip has the
  VIDEO block). The same reply also carries items of other projects. In a project of 68
  clips it was 272 KB.
- **Cancelled replies (2026-10-25).** The page cancels some replies once it has read them
  (`net::ERR_ABORTED` after the data arrived): the media list of a large project, and at
  times an image reply. Chrome keeps no body for a cancelled request, so reading it after
  the fact fails with "No data found for resource". StudioWright opens a DevTools session
  of its own and streams each wanted reply (`Network.streamResourceContent`), which keeps
  the data however the request ends. One request can also carry several RPCs
  (`rpcids=a,b`).

## UI facts

- **Two layouts (2026-12-17).** Classic (Pro accounts): the prompt box always shows its
  settings button; image/video and frames/ingredients are radios in the pane; a switch
  (`button.switch`, icon `spark` / `spark_off`) turns the agent on, which hides the settings
  button. Direct (early release for Ultra, `flow-prompt-box.is-agent-centric`): the box
  belongs to the agent; typing `/` opens `flow-direct-command-menu` with `image`, `videocam`
  and `motion_blur` (start/end frames), and the chosen command shows as a chip and brings the
  settings button. Submitting without the chip would hand the prompt to the agent, so
  StudioWright checks for it every time. The chip's close button has the same icon as the
  box's clear button.
- **The agent's box (2026-12-18).** Inside the direct layout's `flow-prompt-box` sits
  `flow-creative-agent-prompt-box` > `flow-base-prompt-box` (composer, settings button,
  `flow-generate-icon-button`). The classic box holds the same agent box while its agent
  switch is on, with the settings button hidden and no slash commands. Its
  `right_panel_open` button ("use side panel") moves the agent box into `flow-agent-panel`,
  and the page then has no `flow-prompt-box` at all (issues #5 and #6 saw this on a Pro
  account). The panel's header has `forum` (sessions), `settings_2` (agent settings: ask
  before generating, default image and video settings, memory) and `right_panel_close`;
  closing it puts the box back, and the switch then turns the agent off. Every selector is
  scoped to either box. A project id Flow does not know redirects to `/404?reason=project`.
- Image settings (both layouts): aspect menu with 14 ratios, model menu, then, per model and
  account, resolution (`1k` / `2k`, Nano Banana 3) and a thinking level (three buttons with
  translated texts after `.settings-thinking-level-heading`). Flow remembers the last choice
  for the next job, so the model's preset (3: 2k, medium; 2.1: high) is set again each time.
- Choosing an entry in a media picker attaches it and closes the picker. Its "add to prompt"
  button, when pressed while the picker closes, fails as detached.
- A grid tile's name is the `aria-label` of `flow-grid-tile-container`.
- Since 2026-10-11 the project page has a left sidebar (all media, images, videos,
  characters, scenes, uploads) and shows two large tiles per row. The grid is a virtual
  scroller (`.cdk-virtual-scrollable`): only ~16 tiles exist at a time, and a project of
  270 media is ~52,000 px tall. Tiles carry `img[data-media-id]` and their title as text.
  StudioWright scrolls that container itself (from where the medium should be, by its age
  among the project's media) rather than with the mouse wheel.
- The prompt box's own add button opens a picker with tabs and a search field. Search
  matches display names; uploads are named after the staged file (`sw-<sha256[:10]>.jpg`),
  so an old upload is attached by searching its name. Clicking a result attaches it.
- A medium's display name is the edit view's `input.editable-text-input`; typing a name and
  Enter saves it (the grid and `Zzl0ze` show it at once; the edit view may show the old name
  until the project is reopened). Generated media get an AI summary title by default (2026-10-26).
- `/project/<id>/edit/<media id>` opens a medium's edit view directly (a workflow id works
  too), so sized downloads and fresh URLs need no grid. Generated media offer
  `1K` / `2K` / `4K` there; uploaded images have no size menu and download at once.
- The interface follows the account's language (it switched to Turkish); selectors use
  icon ligatures, classes and tokens Flow does not translate.

- Icons are Material ligatures (`mat-icon` text), which do not change with the UI
  language, so selectors use them: `more_vert` → `add_2` attaches a reference,
  `motion_blur` (Animate) sets a start frame, `crop_free` / `chrome_extension` pick the
  frames / ingredients mode.
- Settings live in an overlay pane with radio groups (aspect, count, model, duration,
  resolution); the pane sometimes needs a second click to open.
- The end frame is set from the empty chip → the asset whose `/asb/<token>` matches the
  grid image → "add to prompt".
- Upload: Ctrl+U after blurring the composer, with the media picker's upload button as a
  fallback (the first add button of the direct layout's page makes a collection). Do not reload after an upload: a reloaded grid lags one upload behind.
- Sized downloads come from the edit view's download menu; entries are matched by their
  leading token (1K, 2K, 4K, 8K, 270p, 360p, 720p, 1080p). Nano Banana 3's 2K is an original. The button is disabled until the
  medium has loaded.

**Omni 1.2 Flash (2026-11-07).** The model menu lists it first. Each entry keeps the
model's name in `span.label`; Omni 1.1, Veo Fast and Veo Quality also carry a caption
(`span.caption`, "removed on 5 Dec"), so an entry's whole text no longer ends with the
name. Omni 1.2 picks its length with a slider (`flow-duration-slider`, a range input of
13 steps for 3-15 s, keyboard-operable) instead of the 4/6/8/10 s radios Omni 1.1 keeps.

## Prices and pacing

Upscales are paced on their own (60 s + jitter) and pause for an hour after a refusal;
the refusal is read from the `SPrCad` reply, because the page itself shows nothing.
Flow's credit balance is not shown as a number in the project view; StudioWright asks for it
the way the page does (`nzlxg`).

| Job | Flow credits |
| --- | --- |
| Image (any Nano Banana model) | 0 (daily quota) |
| Omni 1.1 Flash (withdrawn), 720p, 4 / 6 / 8 / 10 s | 7 / 10 / 12 / 15 (not linear) |
| Omni 1.2 Flash, 720p, 3-10 s / 11-15 s | 3 a second / 6 a second (8 s = 24, 15 s = 60) |
| Omni 1.2 Flash, 360p, 3-10 s / 11-15 s | 1 a second / 2 a second (15 s = 20) |
| Veo Lite | 10; 5 on Ultra at 4, 6 or 8 s (2026-12-17). A start frame does not change a price |

Prices are read from Flow's own settings pane before submitting (`--dry-run`,
`--max-credits`). Submits are spaced 20 s apart plus 0-6 s of jitter per profile, across
processes (SQLite).

**What "unusual activity" followed (9,000 recorded submits, October to December 2026).**

| Situation | Images refused | Clips refused |
| --- | --- | --- |
| within a running series | 0.3 % | 5 % |
| 20-45 s after the previous submit | 0.2 % | 0 of 32 |
| 3-5 min after the previous submit | 0.7 % | 8 % |
| 30 submits or more in the last hour | 0.4 % | 1 % |
| first job on a project page just opened, within a minute of the last job | 2 % | |
| first job after 90 min to 12 h on a page left open | 5 % | 14 of 20 |
| again 30-35 min after a refusal | 10 % | 39 % |
| again 45-60 min after a refusal | 2 % | 10 % |

So the number of jobs is not what Flow objects to at this scale; a neglected or barely loaded
page is, and coming back too soon. One account had nearly all refused clips (145 of 149) while
others doing the same work had almost none. Hence: a page open for 20 min and idle for 10 is
loaded again, a fresh page settles for 12 s before its first submit, the cooldown is 45 min and
doubles on a refusal in a row, and Chrome is closed for it. Nothing here disguises the
automation or touches the check itself.

## Measured times (warm tab)

| Job | Time |
| --- | --- |
| Image with one reference (upload, attach, generate, download) | 18-22 s |
| Nano Banana Pro 9:16 with a new upload | 27 s |
| 4 s clip with start and end frames | 30 s |
| Ingredients clip | 51 s |
| Veo Lite 9:16 | 61 s |
| 720p clip saved as 1080p | 70 s |
