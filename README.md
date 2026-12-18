<div align="center">

<img src="docs/media/banner.jpg" alt="A lighthouse keeper on a cliff at night; the light guides three ships home. Made with StudioWright and Nano Banana 3." width="100%">

# StudioWright

**Google Flow and Google Flow Music, from your terminal and your AI agent.**

Images, video clips and songs, made in your own signed-in Chrome on your own plan.<br>
No API key. No cookie export. No captcha solver. No browser extension.

[![Release](https://img.shields.io/github/v/release/umutkocak/studiowright?color=0b7285)](https://github.com/umutkocak/studiowright/releases/latest)
[![CI](https://github.com/umutkocak/studiowright/actions/workflows/ci.yml/badge.svg)](https://github.com/umutkocak/studiowright/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![MCP server](https://img.shields.io/badge/MCP-22%20tools-6E56CF)
![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-D97757)

[Start](#start-in-two-minutes) · [Agents](#connect-your-ai-agent) · [Models](#models) · [Credits](#your-credits-are-safe) · [Commands](#commands) · [FAQ](#faq)

</div>

StudioWright is an open-source command line tool and MCP server for
[Google Flow](https://flow.google.com) and [Google Flow Music](https://www.flowmusic.app).
It makes Nano Banana images, Omni and Veo video, and Lyria songs from Claude Code, Codex,
Cursor, Gemini CLI, any other MCP client, or a shell script, and saves the original files to
your disk.

```bash
sw image "a lighthouse keeper in a teal coat, flat textured 2D" --model nano-banana-3 --aspect 21:9
sw video "he turns towards the sea" --start keeper.jpg --duration 4 --max-credits 12
sw music "moody indie folk, warm male vocal" --lyrics-file chorus.txt --length 1:00
```

> [!IMPORTANT]
> This is an independent, unofficial project, not affiliated with, endorsed or sponsored by
> Google. It works in **your** browser and spends **your** credits. Please read the
> [disclaimer](#disclaimer).

## At a glance

| | |
| --- | --- |
| **Images** | Nano Banana 3 (1K/2K), 2.1 and 2 Lite · 14 aspect ratios · 1-4 at once · reference images · thinking level |
| **Video** | Omni 1.2 Flash (3-15 s, 360p/720p) and Veo 3.1 Lite · text, start frame, start and end frame, or ingredients |
| **Music** | Lyria 4 and 3.5 · songs with your lyrics or instrumentals up to 5:00 · extend, cover, replace, vary, trim, stems, video · your own audio |
| **Ways in** | CLI (`sw`), MCP server with 22 tools (`sw mcp`), Claude Code plugin |
| **Typical time** | image 20-30 s · clip 30-60 s · song 40-50 s |
| **Cost** | free and MIT-licensed; images cost no Flow credits, clips and songs use your plan's |
| **Runs on** | Windows, macOS and Linux with Google Chrome (used daily on Windows; tests run on all three) |

## Made with StudioWright

<table>
<tr>
<td width="50%"><img src="docs/media/keeper.jpg" alt="A lighthouse keeper in a teal coat on a cliff at night"><br><sub><b>keeper</b> · Nano Banana 2.1 · style from a reference image · 22 s</sub></td>
<td width="50%"><img src="docs/media/keeper-closeup.jpg" alt="Close-up of the same lighthouse keeper"><br><sub><b>keeper-close</b> · the same character, by naming the first job · 21 s</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/media/keeper-clip.gif" alt="The keeper turns towards the sea"><br><sub><b>keeper-clip</b> · Omni 1.2 Flash, 4 s, 360p, from the first image · 31 s · 4 credits</sub></td>
<td width="50%"><a href="docs/media/beacon-in-the-dark.mp4"><img src="docs/media/beacon-cover.jpg" alt="Cover art of the song Beacon in the Dark: a lighthouse in a storm"></a><br><sub><b>Beacon in the Dark</b> · written and sung by the Flow Music Producer · 37 s · 5 credits<br><a href="docs/media/beacon-in-the-dark.mp4">▶ listen (MP4)</a> · <a href="docs/media/beacon-in-the-dark.mp3">MP3</a></sub></td>
</tr>
</table>

The pictures and the clip are one small [batch file](#batches-that-finish), where each job
builds on an earlier one. The song took two chat messages. The banner is Nano Banana 3 with
the first picture as its reference.

## Start in two minutes

You need Google Chrome, [uv](https://docs.astral.sh/uv/getting-started/installation/), and a
Google account with a Flow plan (and a Flow Music plan for songs).

```bash
# 1. Install
uv tool install git+https://github.com/umutkocak/studiowright

# 2. Sign in once, by hand, in the Chrome window that opens; then close it
sw auth login
sw auth login --url https://www.flowmusic.app/    # only for music

# 3. Check everything; this is free
sw doctor

# 4. Make something
sw project create "My first project"
sw image "a red fox in the snow, flat 2D" --aspect 1:1
```

Files land in `Downloads/studiowright`; `--out` changes that and `--json` adds ids, sizes and
timings. `sw window hide` moves StudioWright's Chrome off the screen. (Do not minimize it: a
minimized Chrome stops drawing, and the page stalls.)

To update, run the install command again with `--force`; `sw doctor` tells you when there is
a newer release.

## Connect your AI agent

| Client | One step |
| --- | --- |
| **Claude Code** | `claude plugin install studiowright --marketplace umutkocak/studiowright` |
| **Codex** | `codex mcp add studiowright -- sw mcp` |
| **Gemini CLI** | `gemini mcp add -s user studiowright sw mcp` |
| **Any other MCP client** | command `sw`, arguments `mcp` |

The Claude Code plugin brings the MCP server and a skill that teaches Claude the options,
prices and safe habits. It starts its own matching StudioWright release through `uvx`, so it
works without step 1 above. Then just ask:

> Make a 16:9 image of a lighthouse keeper, then a 4-second clip where he turns to the sea.
> Tell me the price first.

> Write a one-minute instrumental for a documentary intro and give me the stems.

**An agent that cannot spend.** `sw mcp --no-spend` leaves out every tool that can cost
credits. Images, downloads, stems and all the reading tools stay.

Making things takes real time (an image ~20 s, a clip up to a few minutes), so give the
client a generous tool timeout where it has one; the examples below do.

<details>
<summary><b>Claude Code without the plugin</b></summary>

```bash
claude mcp add --scope user studiowright -- sw mcp
```

For long video jobs, raise the tool timeout, e.g. `MCP_TOOL_TIMEOUT=900000`.
</details>

<details>
<summary><b>Claude Desktop</b></summary>

Settings → Developer → Edit Config, then add the server to `claude_desktop_config.json`
(`%APPDATA%\Claude\` on Windows, `~/Library/Application Support/Claude/` on macOS):

```json
{
  "mcpServers": {
    "studiowright": { "command": "sw", "args": ["mcp"] }
  }
}
```

Quit Claude Desktop completely and start it again.
</details>

<details>
<summary><b>Cursor</b></summary>

`~/.cursor/mcp.json` (all projects) or `.cursor/mcp.json` (one project):

```json
{
  "mcpServers": {
    "studiowright": { "command": "sw", "args": ["mcp"] }
  }
}
```
</details>

<details>
<summary><b>VS Code (GitHub Copilot)</b></summary>

`.vscode/mcp.json` (note the `servers` key):

```json
{
  "servers": {
    "studiowright": { "type": "stdio", "command": "sw", "args": ["mcp"] }
  }
}
```

For all workspaces, run **MCP: Open User Configuration** and add the same entry.
</details>

<details>
<summary><b>Codex CLI</b></summary>

```bash
codex mcp add studiowright -- sw mcp
```

or in `~/.codex/config.toml`:

```toml
[mcp_servers.studiowright]
command = "sw"
args = ["mcp"]
tool_timeout_sec = 900
```
</details>

<details>
<summary><b>Gemini CLI</b></summary>

```bash
gemini mcp add -s user studiowright sw mcp
```

or in `~/.gemini/settings.json`:

```json
{
  "mcpServers": {
    "studiowright": { "command": "sw", "args": ["mcp"], "timeout": 900000 }
  }
}
```
</details>

## Models

| | Model | `--model` | Takes | Flow credits |
| --- | --- | --- | --- | --- |
| Image | Nano Banana 2.1 (default) | `nano-banana-2.1` | `--thinking low\|medium\|high` | 0 |
| Image | Nano Banana 3 | `nano-banana-3` | `--resolution 1k\|2k`, `--thinking` | 0 |
| Image | Nano Banana 2 Lite | `nano-banana-2-lite` | | 0 |
| Image | Nano Banana Pro | `nano-banana-pro` | leaves Flow on 22 December 2026; already gone for some accounts | 0 |
| Video | Omni 1.2 Flash (default) | `omni-flash-1.2` | `--duration 3`-`15`, `--resolution 360p\|720p` | 720p: 3 a second, 6 beyond 10 s<br>360p: 1 a second, 2 beyond 10 s |
| Video | Veo 3.1 Lite | `veo-lite` | `--duration 4\|6\|8` where the account offers it | 10 (5 on Ultra) |
| Music | Lyria 4 (default), Lyria 3.5 | `lyria-4`, `lyria-3.5` | `--length 0:15`-`5:00`, `--bpm`, `--seed` | about 5 Flow Music credits a song |

Prices as seen on 17 December 2026. They differ between accounts and change; `--dry-run`
shows yours for free. Images have a daily quota instead of a price. `sw models --live` reads
the menus your account sees right now, with Google's own retirement notes.

**Image aspects:** 8:1, 4:1, 21:9, 16:9, 3:2, 4:3, 5:4, 1:1, 4:5, 3:4, 2:3, 9:16, 1:4, 1:8.
**Video aspects:** 16:9 and 9:16.

### Inactive models

Google withdrew Omni 1.1 Flash (`omni-flash`), Veo 3.1 Fast and Veo 3.1 Quality from Flow on
7 December 2026, and Lyria 3 Pro from Flow Music. StudioWright still knows them, but refuses
such a job before it opens the page and names the successor, so an old script never spends
on a different model without being told. Should one return for your account,
`STUDIOWRIGHT_ALLOW_RETIRED=1` uses it.

## Your credits are safe

- **The price first.** `--dry-run` sets the clip up, reads Flow's own price and submits
  nothing. `--max-credits N` refuses a clip that costs more, or whose price cannot be read.
- **Nothing half-ready is submitted.** If a frame or reference did not attach, the job stops.
- **Never paid twice.** A submitted job is never repeated on its own. When a clip was made
  but did not arrive, `sw recover JOB_ID` fetches it, and so does a batch you run again.
- **Every error answers two questions:** were credits spent, and what now?

```json
{
 "ok": false,
 "error": "NotReady",
 "message": "the clip was not ready within 600 s; it may still finish: sw download 7b7c6706-…",
 "charged": "maybe",
 "next_step": "recover",
 "exit_code": 14,
 "job_id": "b0c6290af290"
}
```

<details>
<summary><b>Exit codes and next steps</b></summary>

| Exit code | Meaning | `charged` | `next_step` |
| --- | --- | --- | --- |
| 0 | done | | |
| 1 | something else failed | no / maybe | `retry` |
| 2 | wrong option or missing file | no | `fix_input` |
| 3 | not signed in | no | `sign_in` |
| 10 | Google asked for a break (`retry_after_s`) | no | `wait` |
| 11 | daily quota of the model reached | no | `other_model` |
| 12 | the prompt or file was refused | no | `fix_input` |
| 13 | dearer than `--max-credits`, or price unreadable | no | `fix_input` |
| 14 | made or maybe made, but not delivered | maybe / yes | `recover` |
| 15 | a part of the page moved | no / maybe | `report` (run `sw doctor`) |
| 16 | no such medium in the project, or no such project | no | `fix_input` |

With `--json` the error is printed as above; MCP tools return the same facts.
</details>

## When Google asks for a break

Flow sometimes answers a job with "unusual activity". Nothing is charged then, but asking
again at once makes it worse. StudioWright does not disguise itself or work around the
check; it stops, waits and tries to give no reason for it. What it does is based on 9,000
recorded jobs:

- **It was not the pace.** Jobs 20 seconds apart were refused no more often than jobs minutes
  apart, so the default gap stays at 20 s.
- **It was the first job on a neglected page.** After hours of idling, clips were refused in
  14 of 20 cases, against 1 in 20 within a running series. StudioWright loads such a page
  again, and gives a page that has just loaded time to finish before the first job.
- **Half an hour was too short a break.** The cooldown is 45 minutes, doubles when a refusal
  follows a refusal, and starts over with a fresh Chrome.
- **Batches wait.** `sw run` sleeps through the cooldown and goes on where it stopped.

Some accounts are refused far more than others, whatever you do. `sw pace` shows where yours
stands.

## Commands

`sw --help` and `sw <command> --help` show every option.

```bash
# Images and video
sw image "PROMPT" [--model M] [--aspect A] [--count 1-4] [--ref FILE_OR_ID ...]
                  [--resolution 1k|2k] [--thinking low|medium|high]
                  [--size 2K|4K|8K] [--no-download] [--out DIR] [--json]
sw video "PROMPT" [--model M] [--duration S] [--resolution 360p|720p] [--aspect 16:9|9:16]
                  [--start FILE_OR_ID] [--end FILE_OR_ID]
                  [--mode ingredients --ref FILE_OR_ID ...] [--count 1-4]
                  [--dry-run] [--max-credits N] [--size 1080p|4K|270p] [--no-download] [--json]

# Files and jobs
sw download MEDIA_ID ... [--size 2K|1080p]     # any medium of the project again
sw recover JOB_ID                              # what a failed job had made
sw jobs | sw job JOB_ID                        # history; one job in full
sw upload FILE ...                             # references, uploaded once and reused
sw media list | sw media rename ID TITLE ...
sw run BATCH.jsonl [--keep-going] [--no-wait]

# Account and upkeep
sw project create "TITLE" | use ID | list
sw credits [--all]                             # live balances, free
sw models [--live]                             # what exists, what your account sees
sw doctor [--music]                            # is every part of Google's page still there?
sw pace [set --gap S | wait]                   # pacing and cooldown
sw clean [--dry-run]                           # free disk space
sw window show|hide | sw stop | sw mcp [--no-spend]
```

`--ref`, `--start` and `--end` take a file or a media id from an earlier result. A file is
uploaded once per project and recognised by its content afterwards.

### Music

`SONG` is a song id, a unique start of one, a flowmusic.app link, or `last`.

```bash
sw music "SOUND" [--lyrics TEXT | --lyrics-file FILE] [--length 0:15-5:00] [--bpm N] [--seed N]
                 [--model lyria-4|lyria-3.5] [--title T] [--cover IMAGE | --cover-prompt TEXT]
                 [--format wav|m4a|mp3] [--out DIR] [--json]
sw music extend SONG [--from 0:45] [--until 2:30] [--prompt TEXT]
sw music cover SONG --prompt "slow jazz trio, brushed drums"
sw music replace SONG --start 0:20 --end 0:35 [--prompt TEXT] [--lyrics-file FILE]
sw music variation SONG
sw music trim SONG --start 0:05 --end 0:35     # free
sw music stems SONG                            # free: drums, bass, vocals, other
sw music video SONG                            # free: vertical MP4 over the cover art
sw music download SONG ... [--format wav|m4a|mp3]
sw music chat "MESSAGE" [--audio FILE] [--image FILE] [--confirm-rights]
sw music upload FILE --confirm-rights          # your own audio, then edit it like any song
sw music list | sw music credits
```

`sw music chat` talks to Flow Music's Producer, who can write lyrics, plan a song, listen to
your audio or make the song. Flow Music asks whether you have the rights to files you upload;
`--confirm-rights` is your answer, and StudioWright never gives it for you.

### Batches that finish

One job per line. A job can use an earlier one by its `id`:

```json
{"id": "keeper", "kind": "image", "prompt": "a lighthouse keeper in a teal coat, flat textured 2D", "refs": ["style.png"]}
{"id": "close", "kind": "image", "prompt": "close-up portrait of the same keeper", "refs": ["keeper"]}
{"id": "clip", "kind": "video", "prompt": "he turns his head towards the sea", "start": "keeper", "duration": 4, "max_credits": 12}
{"id": "bed", "kind": "music", "sound": "calm piano underscore", "length": "1:30"}
{"id": "stems", "kind": "music", "action": "stems", "song": "bed"}
```

```bash
sw run shots.jsonl
```

Run it again after an interruption: finished jobs are skipped, and a clip that was paid for
but not delivered is fetched instead of made again. If Google asks for a break, the batch
waits. `--keep-going` continues past a failed job.

<details>
<summary><b>All batch fields</b></summary>

- **Images and video:** the same names as the options (`model`, `aspect`, `count`,
  `resolution`, `thinking`, `duration`, `mode`, `start`, `end`, `refs`, `size`,
  `max_credits`, `project`, `out`). Paths are relative to the batch file.
- **Music `action`:** `create` (default), `extend`, `cover`, `replace`, `variation`, `trim`,
  `stems`, `video`. Extend, replace and trim take their times as `start` / `end`.
- **`name`** gives the results that name in Flow's project grid (`V03`; several become
  `V03-1`, `V03-2`), and `start_name` names a clip's start frame.
- Results are added to `shots.jsonl.results.jsonl`, one line per job.
</details>

### MCP tools

| Tool | What it does |
| --- | --- |
| `flow_generate_image` / `flow_generate_video` 💳 | everything `sw image` and `sw video` do |
| `flow_recover` / `flow_job` | fetch what a failed job made; one job's record |
| `flow_upload` / `flow_download` / `flow_list_media` | references in, files out, what a project holds |
| `flow_create_project` / `flow_use_project` | where Flow keeps the work |
| `flow_options` / `flow_status` / `flow_credits` | models and options; recent jobs; live balance |
| `flow_pace` / `flow_doctor` | pacing and cooldown; is Google's page still as expected |
| `music_generate` 💳 / `music_edit` 💳 / `music_chat` 💳 | new songs; extend, cover, replace, vary, trim; the Producer |
| `music_stems` / `music_video` / `music_download` / `music_upload` / `music_library` | free: stems, MP4, files, your audio, songs and balance |

💳 can spend credits; `sw mcp --no-spend` leaves these out (`flow_generate_image` stays, it is free).

## Small on your disk

- Copies made for uploading are deleted right after the upload, and old failure screenshots
  after two weeks.
- StudioWright's Chrome may cache 64 MB of web files, not gigabytes.
- `--no-download` leaves results in Flow until you want them; `sw download` gets them later.
- `sw clean --dry-run` shows what could go, `sw clean` removes it: leftovers and Chrome's
  caches, never sign-ins, the job history or your files.

## How it works

```mermaid
flowchart LR
    A["You, Claude or any MCP client"] -->|"sw … / MCP tools"| B["StudioWright"]
    B -->|"DevTools on 127.0.0.1"| C["Your Chrome<br/>own profile, signed in by you"]
    C -->|"types, clicks, chooses files"| D["Google Flow"]
    C -->|"types, clicks, chooses files"| E["Google Flow Music"]
    D -. "replies are read" .-> B
    E -. "replies are read" .-> B
    B --> F[("your files")]
```

- It starts your installed Chrome with a profile of its own and attaches to it on your
  machine. Chrome keeps running between commands, so the next job finds a warm, signed-in tab.
- Everything that generates or uploads goes through Google's own page, by typing, clicking
  and choosing files. Those requests are never intercepted, replayed or rewritten, and the
  page's protective tokens are never touched.
- The page's replies are read to learn ids, progress and errors. Three lookups that carry no
  such token are asked from the page itself: a new project, a file's address, your balance.
- Nothing goes to anyone but Google. (`sw doctor` also asks GitHub for the latest version.)
  You type your password yourself, in Chrome.

It handles both layouts Flow has at the moment: the classic prompt box, and the agent-first
one Ultra accounts are getting, where it uses the direct commands so that nothing is handed
to the agent. When Flow's agent is on in the classic layout (inline or in its side panel),
StudioWright closes the panel and switches the agent off. Notes for the curious: [Flow](docs/notes/flow.md) ·
[Flow Music](docs/notes/flow-music.md).

## How it compares

| | Paid model APIs | Cookie-based wrappers | Hosted relays | **StudioWright** |
| --- | :---: | :---: | :---: | :---: |
| Uses the credits of your Flow / Flow Music plan | ✗ | ✓ | ✓ | **✓** |
| No API key, no per-call bill | ✗ | ✓ | ✗ | **✓** |
| Your session stays on your machine | ✓ | ✗ | ✗ | **✓** |
| No captcha solving, no forged tokens | ✓ | ✗ | ? | **✓** |
| Images, video **and** music in one tool | ✗ | ✗ | partial | **✓** |
| Works without a browser window | ✓ | ✓ | ✓ | ✗ |

The last line is the price of the others: StudioWright needs a real Chrome on a computer with
a display. It can stay off-screen.

## FAQ

**Is this an official Google tool?** No. See the [disclaimer](#disclaimer).

**Do I need a Gemini or Vertex API key?** No. It uses the web apps and the plan you have.

**What does it cost?** The tool is free. Images cost no Flow credits, clips and songs cost
what the web apps charge; see [Models](#models).

**Can an agent spend my credits without asking?** Not with `sw mcp --no-spend`. Otherwise the
tools tell it to ask first, and `max_credits` caps each clip.

**Can I use several Google accounts?** Yes, each as a [profile](#several-google-accounts) with
its own sign-in, queue and credits.

**Does it run on a server?** Only with a display and a Chrome you signed in to by hand.

**Which languages of Flow work?** All of them: it looks for icons and structure, not words.
Flow Music is expected in English or with its English buttons.

**Will my account be blocked?** Nobody can promise it will not. Automating a web app can be
against its terms. StudioWright keeps a human pace and stops when Google asks, but the risk is
yours.

## Troubleshooting

<details>
<summary><b>"not signed in"</b></summary>

`sw stop`, then `sw auth login` (Flow) or `sw auth login --url https://www.flowmusic.app/`
(Flow Music). Sign in and close the window.
</details>

<details>
<summary><b>It worked yesterday and fails today</b></summary>

Google changes its pages without notice. `sw doctor` opens every menu StudioWright uses, reads
it, closes it again and names the part that moved, with a screenshot. It also says when a newer
StudioWright is out. Please open an issue with its output.
</details>

<details>
<summary><b>A job is stuck or slow</b></summary>

Check that StudioWright's Chrome window is not minimized, and run `sw -v …` to see each step.
`sw jobs` shows recent errors.
</details>

<details>
<summary><b>The clip is in Flow but not on my disk</b></summary>

`sw recover JOB_ID`, or `sw download MEDIA_ID`. `sw media list` shows what a project holds.
Neither generates anything.
</details>

<details>
<summary><b>2K, 4K or 1080p downloads are refused</b></summary>

Flow limits how many upscales an account may ask for in a row. StudioWright stops at the first
refusal, pauses upscales for an hour and saves the originals meanwhile. Nano Banana 3 makes 2K
by itself and needs no upscale.
</details>

<details>
<summary><b>The MCP client cannot start the server</b></summary>

Give it the full path of `sw`. The Claude Code plugin needs `uvx` (part of uv) on the PATH.
`sw mcp` in a terminal should wait silently. If uv reports an invalid wheel, run
`uv cache clean` once.
</details>

## Configuration

| Variable | Meaning | Default |
| --- | --- | --- |
| `STUDIOWRIGHT_PROFILE` | profile (Google account) to use | `default` |
| `STUDIOWRIGHT_OUTPUT` | where files are saved | `Downloads/studiowright` |
| `STUDIOWRIGHT_HOME` | data folder: profiles, job history, screenshots | `%LOCALAPPDATA%\studiowright` on Windows |
| `STUDIOWRIGHT_GAP_S`, `STUDIOWRIGHT_JITTER_S` | time between two submits; overrides `sw pace set` | 20 s + 0-6 s |
| `STUDIOWRIGHT_COOLDOWN_S` | break after an unusual-activity refusal | 2700 s |
| `STUDIOWRIGHT_UPSCALE_GAP_S`, `STUDIOWRIGHT_UPSCALE_JITTER_S` | time between two upscaled downloads | 60 s + 0-20 s |
| `STUDIOWRIGHT_UPSCALE_COOLDOWN_S` | break of upscales after a refusal | 3600 s |
| `STUDIOWRIGHT_IMAGE_TIMEOUT_S` | how long to wait for an image | 240 s |
| `STUDIOWRIGHT_ALLOW_RETIRED` | `1` lets [inactive models](#inactive-models) through | off |
| `STUDIOWRIGHT_SOURCE` | what the Claude Code plugin runs with `uvx --from` | the plugin's own release |

### Several Google accounts

Each profile is one signed-in Google account with its own Chrome, queue and credits.
Profiles run in parallel; jobs on the same profile take turns.

```bash
sw --profile account-1 auth login     # name it as you like; sign in, close the window
sw --profile account-1 image "…"      # or set STUDIOWRIGHT_PROFILE=account-1
sw auth list                          # each profile and the account it is signed in to
sw auth rename account-1 studio       # keeps the sign-in, projects and settings
sw auth logout studio                 # removes the profile from this computer
```

`logout` deletes only the profile's Chrome data and StudioWright's records of it.
Downloaded files stay where they are, and the projects stay in your Google account.
Both `rename` and `logout` wait until that profile's Chrome is closed (`sw stop`).

## Development

```bash
uv sync
uv run pytest            # offline: no browser, no account
uv run ruff check src tests spikes
```

`src/studiowright/flow/` drives Flow, `music/` drives Flow Music, and `studio.py` adds locks,
pacing, job records and downloads. `spikes/` holds the small scripts that mapped the pages;
their notes say when one costs credits.

Issues and pull requests are welcome, above all when Google has moved something: the output of
`sw doctor` is the best start. Thanks to everyone who has contributed code:
[chevalG](https://github.com/umutkocak/studiowright/pull/2),
[itxtoledo](https://github.com/umutkocak/studiowright/pull/3),
[lucianperry and iron6909](https://github.com/umutkocak/studiowright/pull/4).

## Disclaimer

- StudioWright is not affiliated with, endorsed or sponsored by Google LLC. Google, Flow,
  Flow Music, Veo, Nano Banana and Lyria are trademarks of Google LLC.
- The MIT license covers this code only. It grants no rights to Google's services or to
  what they generate. Your use of Flow and Flow Music, and of their output, is governed by
  Google's terms and your plan.
- Automated use of a web app may conflict with its terms. Use your own account, at your
  own risk and at a human pace. StudioWright stops when Google asks it to.
- The web apps can change at any time and break StudioWright until it is updated.

## License

[MIT](LICENSE) © 2026 Umut Koçak
