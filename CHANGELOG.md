# Changelog

Notable changes to Mittler. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions before 0.9.0 were development builds used by the author and were not published; they are summarized here so the history of each feature is visible.

## [0.19.0] (alpha) - 2026-12-27

### Added
- Watch the preview, a clip interval or a video take in a full-screen player. Tap the picture to bring back the playback controls and time bar.

### Changed
- Review takes on a separate screen with a scrollable list. In portrait, 16:9 videos fill the screen width.
- Slimmer scene tabs, timeline ruler and selection footer leave more room for tracks on phones.

## [0.18.0] (alpha) - 2026-12-27

### Added
- Render or cancel a preview from your phone. The player switches to the completed video at the current playhead without changing the timeline or the editor's preview.
- Double-tap a speech or video plan clip to review audio, video and frame takes. Agents can see the take being reviewed. Auditioning leaves the project's active take unchanged.
- The file menu opens another scene in the current project in a shared tab. Anyone who can access the link can now open sibling scenes, review their takes and start preview renders on the host PC.

## [0.17.0] (alpha) - 2026-12-26

### Added
- A portrait, read-only preview player for phones over Tailscale. Share a scene from the editor or CLI, switch between projects, review exported video or stills, and stop sharing independently of the editor.
- Agents can inspect the phone's playhead, selected track and clip, connection and paused frame using `web-preview state --frame`.

## [0.16.0] (alpha) - 2026-12-24

### Added
- Exporting from the editor, API or command line now locks timeline editing in the affected tabs by default. A setlist locks all of its scenes and leaves unrelated tabs editable.
- Select **Unlock** above the timeline to edit that scene, or clear the checkbox before exporting. Playback, seeking and cancellation stay available. Locks end on completion, failure or cancellation.
- Agents can use `export --setlist`, opt out with `--no-lock`, and check or change the current scene’s lock with `export-lock status|on|off`. Files and editing APIs remain writable.

## [0.15.1] (alpha) - 2026-12-22

### Fixed
- Parallel video exports now use cumulative frame counts when joining chunks. Small MP4 timing errors could add up and stop a setlist export even when every frame was present.
- Setlist audio follows the cumulative frame count at each scene boundary, including repeated scenes at fractional frame rates.
- Timing errors now identify the scene and show expected and measured frame counts, durations and the difference in milliseconds and frames.

## [0.15.0] (alpha) - 2026-12-21

### Added
- Choose **New project** or **Add a scene to this project** from the editor's **＋ New** button. New scenes open in a separate VS Code tab with empty tracks and the current scene's project settings.
- Agents can create the same empty timeline with `new-scene`. Existing files are never overwritten.

## [0.14.3] (alpha) - 2026-12-21

### Fixed
- Background exports no longer rebuild other timelines when a custom cache is inside the project. Changes to unused media update the asset list without refreshing the preview or interrupting background rendering.

## [0.14.2] (alpha) - 2026-12-21

### Changed
- Removed named video generation models from the guides, examples and project instructions. Agents now check the user's request, each clip's override and the project default before choosing an appropriate model.

## [0.14.1] (alpha) - 2026-12-20

### Changed
- Agent instructions now explicitly prohibit editing failed video takes without permission to pass review. Review the original and any authorized revision separately.

## [0.14.0] (alpha) - 2026-12-20

### Added
- Update a project's AI instructions from the installed extension in project settings. Keep a backup of replaced files and preserve project notes outside the managed sections.

## [0.13.0] (alpha) - 2026-12-20

### Added
- Select and export a setlist from the editor toolbar. Follow scene progress, cancel an export and open the finished MP4 in its folder. The editor suggests a new name if the file already exists.
- Report plans with both frame images to agents through editor state and hooks. Block AI video requests for those plans before submission and link to the video rules.

## [0.12.0] (alpha) - 2026-12-20

### Added
- Agents can target separate `*.cut.json` files in one project. Each editor tab has independent state, caches, job results and export paths.
- Export a `*.setlist.json` as one MP4 with FFmpeg. Repeated scenes render once per export.

## [0.11.2] (alpha) - 2026-12-14

### Changed
- The editor reuses unchanged rows in the metadata panel and prioritizes visible video thumbnails when the timeline changes.
- Cut alignment checks and batch subtitle updates now look up matching clips in a single pass.
- The renderer finds clips for the frame cache faster and skips unnecessary floating-point conversions on frames without active v7 effects.

## [0.11.1] (alpha) - 2026-12-12

### Fixed
- Settings now keeps available sections usable when a request fails. If the local server disconnects, the dialog offers a retry and shows how to copy any unsaved timeline before reopening the project.

## [0.11.0] (alpha) - 2026-12-12

### Added
- Create a project directly in an empty VS Code folder from the status bar or the Explorer toolbar. The timeline opens in the same window.

## [0.10.2] (alpha) - 2026-12-12

### Changed
- Split the development rules and test instructions. The editor smoke suite now creates disposable projects and media for nine browser checks, including a simulated video queue.

### Fixed
- Cancelling an export during renderer startup now preserves the stop request. Master exports also keep it when switching to rendering.
- Repeated GPU renders could differ by a few pixels where reflections meet the floor. Rendering now synchronizes these passes.
- Smoke checks now handle both supported ffmpeg filter syntaxes, project frame rates and small character preset libraries.

## [0.10.1] (alpha) - 2026-12-12

### Changed
- The AI starter guide now opens with shared project rules and a task index. Agents can read detailed instructions as needed. Existing section numbers still work.
- New projects include a shorter `AGENTS.md`. Existing projects keep their own instructions.

## [0.10.0] (alpha) - 2026-12-12

### Added
- Open Settings from the editor toolbar to manage editor preferences, project defaults and Mittler user settings.
- Check local generation tools, credential availability and the VOICEVOX connection. Register custom connectors by name with instructions for an agent.
- Agents can request a connector, retrieve a file and deliver it as music, sound effects, an image or video asset, a dialogue take or a plan take. Each delivery has its own inbox and can be retried without duplicating clips.

## [0.9.11] (alpha) - 2026-12-12

### Fixed
- Preview and export now account for clip order, distant effect dependencies and scene effects held through the end of a cut. Older frame caches rebuild on demand.
- Seeking during preloading and clearing the cache during playback no longer leave the preview stuck. The AI receives the same cached frame shown when playback stops.
- Adding an unused image keeps the playback video available. Changing the media root refreshes audio and waveforms.
- Master and enhancement caches distinguish upscale sizes and interpolation models.

## [0.9.10] (alpha) - 2026-12-12

### Fixed
- Preview playback picks up external edits at the current playhead position. It discards outdated preloaded frames and skips the previous export until the playback video is up to date.

## [0.9.9] (alpha) - 2026-12-02

### Changed
- Caching and media handling were reworked across the editor, the local server, the render engine and export/master/audio/proxy for speed and lower resource use. Rendered frames are unchanged (bit-identical stills), except tiny anti-aliasing differences on subtitle edges in the preview (export is unchanged). See `docs/キャッシュとメディア高速化.md`. Highlights:
  - Image thumbnails (`/api/imgthumb`) instead of full-size images in the timeline, asset panel and inspector; ETag/304 for static files; persistent media-duration cache.
  - Keep-alive connection to the render server and direct serving of cached preview frames; limited concurrent requests for cached playback, waveforms and thumbnails.
  - Web Audio: limited concurrent decoding, preloading around the playhead, a 256 MB cache.
  - Background rendering and parallel export use resident workers; frame-cache writes happen in the background. Subtitle-only edits can re-export without re-rendering video (`ass_mode`).
  - Master export passes PNG folders directly from upscaling to RIFE; `enhance` runs as a single ffmpeg pipeline; libx264 thread count is tuned for parallel export.
  - Audio mix: input seeking, one-pass output, and a mix cache.
  - Playback videos: browser-playable takes are used without re-encoding; proxy creation uses a hardware H.264 encoder when available (NVENC/QSV/AMF, falls back to libx264; `--no-hw` or `MITTLER_PROXY_NO_HW=1` to disable).
  - Automatic cleanup of thumbnail, waveform and proxy caches.
- Japanese UI wording unified (katakana terms), and secondary texts moved into hover tooltips.

### Fixed
- `fcache.trim()` no longer scans the whole cache on the first frame of every new process; `/api/fcache` now counts and clears `.png` frames.

## [0.9.8] (alpha) - 2026-11-30

### Changed
- Character presets are managed per art style (2D, live-action, 90s anime, … any number). "+ From preset" shows a chip per style; only that style's images are copied, and settings are the common ones with that style's overrides (profile, look, voice/acting, notes) on top. A second style of the same character is added as `<id>_<style>`. API: `preset-add <id> --style <style> [--as <id>]`. Presets in the old format still load as a single style.

### Fixed
- The preset list no longer disappears right after adding a character (the asset panel was redrawn by the file-change notice).

## [0.9.7] (alpha) - 2026-11-29

### Changed
- The TTS "Speed (after)" box now re-applies the speed to the selected take right away, from the original audio, without regenerating (same performance, no TTS usage). Setting 1 or clearing it restores the original speed. New takes keep their pre-speed audio as `raw` (`assets/voice/<name>.raw.wav`); re-timed audio is saved under a new name (`<name>_s<speed×100>.wav`), never overwriting. Takes made before 0.9.7 have no `raw` and still need regenerating.

### Added
- API command `tts-tempo <line> <speed|default>` (same as the box).

## [0.9.6] (alpha) - 2026-11-29

### Added
- A "Log" button (scroll icon) in the top bar opens the messages-and-log window at any time. Any message in the top bar can now be clicked to open it (before, only warnings and errors).

### Fixed
- Playing from cached frames no longer stutters at the start: the first 0.5 s of frames are loaded before the clock and audio start.

## [0.9.5] (alpha) - 2026-11-29

### Changed
- "Send to AI" after drawing on the screen no longer opens the Claude Code extension. Set `mittler.annotate.focusClaudeCode` to `true` to get the old behavior.

## [0.9.4] (alpha) - 2026-11-29

### Added
- Project default video engine `settings.video_engine` (like `settings.image_engine`): used when a plan clip has no `video.engine` and for new plan clips in the editor.
- The project's `.mittler/env.json` records whether local video generation is available.
- Updated agent instructions to cover video engine selection, project defaults and approval requirements.

## [0.9.3] (alpha) - 2026-11-29

### Changed
- Local video generation now accepts start and end images and shares prompt, frame count and seed rules with the file queue adapter. The previous engine ID remains valid. Portrait and other aspect ratios are supported. Defaults are 768p, 4 steps and dense attention. Drafts use 480p, 2 steps and spark attention.

### Fixed
- Corrected the 0.9.2 description of image support. Only the bundled command-line request is text-only.

## [0.9.2] (alpha) - 2026-11-29

### Added
- Added local text-to-video generation with stereo sound. The initial integration supported landscape video, 4–15 s, without image or voice references. See `docs/生成エンジン.md`.

### Changed
- Moved adapter registration and local generation instructions to `docs/生成エンジン.md`. The file queue contract is in `docs/動画生成の受け渡し契約.md`. Tests use a fake client.

## [0.9.1] (alpha) - 2026-11-26

### Changed
- The playback video made after export is now a small H.264/AAC MP4 (fast start) instead of WebM. On some setups VS Code could not open any WebM file. Portrait projects now keep the short side at 540 px. `tools/make_proxy.py --format webm` is still available, and existing projects that point to a WebM keep working.
- The reason a button is disabled is shown in a floating tooltip near the pointer instead of the hint area, so the layout no longer shifts.

### Added
- Click a warning or error in the top bar to open "Messages and log": the full message plus the recent editor log, selectable and copyable.
- The playback video is reloaded after a failed load (on the next play or when the file changes), and the editor switches to rendered frames right away when it cannot be read.

### Fixed
- The GitHub Actions workflow file had a YAML error and never ran.

## [0.9.0] (alpha) - 2026-11-25

First version prepared for public release. It is an **alpha**: features, file formats, and settings may still change. The extension is marked as a preview in VS Code.

### Changed
- New projects are written with `"format": "mittler/py1"` and `"engine": "mittler"`.
- The current names are `mittler.*` (settings), `MITTLER_*` (environment variables), `.mittler/` (per-project state folder), and the Python package `mittler`.
- Projects and machine settings created with pre-release development builds (the earlier name "claude-cut": `"format": "claude-cut/py1"`, `from ccpy …`, `.claude-cut/`, `claudeCut.*`, `CC_*`) still open and render unchanged. These old names are kept for read-only compatibility; nothing new is written with them.

### Removed
- Leftovers of the earlier remote (SSH) rendering mode. Rendering now always runs on the machine running VS Code (use Remote-SSH to work on another machine).

### Added
- `CHANGELOG.md`, `CONTRIBUTING.md`, and a GitHub Actions workflow that runs checks requiring no browser, GPU, or media.
- `docs/技術集/`: production techniques from the author's earlier videos (person masks, face/hand/pose, beats, lyric timing, beat-matched retiming, video generation and lip sync, image generation, voices, text motion, color, verification), rewritten as general guides.

## [0.8.x] - 2026-11-19

### Added
- Image engine "Nano Banana" (Gemini image generation) for planned shots, supporting up to 14 reference images.
- Any image engine can be called per request; the project setting `settings.image_engine` acts as the default, not a restriction.
- Production hints for agents: easing on every motion, OFL fonts for subtitles and lyrics, and guidance on which engine suits generation vs. partial edits.

## [0.7.x] - 2026-11-18

### Added
- HTML layers (effect `html`): a page in the project (Canvas, CSS, three.js) is rendered frame by frame with headless Chromium and composited. Templates: kinetic text, 3D particles, 3D shapes.
- Agent guide sections on writing prompts for image-to-video and music generation.

### Changed
- Background rendering is off by default.

## [0.6.x] - 2026-11-16

### Added
- Rendered frames are kept losslessly on disk (`work/cache/frames/`) and reused by preview, playback, and export; only the range around an edited clip is re-rendered.
- Incremental export, background pre-rendering with a toggle button, and playback from cached frames with markers on the ruler.

### Changed
- Export start and end times are entered as minutes:seconds, matching the playhead display.

## [0.5.x] - 2026-11-16

### Added
- Frame cache (first version) and in-preview playback of generated video takes.
- `stems-place` API to place separated music stems on tracks.

### Changed
- Normal exports are split into more segments than the number of parallel workers.

### Removed
- The bundled extruded-3D-text effect (projects write their own when needed).

### Fixed
- Blender frame cache keys no longer change when a number is saved as `3` instead of `3.0`.

## [0.4.x] - 2026-11-13

### Added
- MIT license, third-party notices, English README, icons (Lucide), and a notice after installation.
- "False Maria" effect pack: six code-only effects (light and tone map, edge neon, shutter flash, gamma and saturation, fade to black with credits, flying hearts).
- Everything a person can do in the editor is available to agents through `python .mittler/api.py`, including visible UI operations and an auto mode that follows the agent's edits.
- OpenAI image engine for planned shots; `tools/watchdog.py` to supervise heavy jobs (time, CPU, memory, swap, GPU).
- `docs/表現の一覧.md`, a catalog of what can be expressed and how.

## [0.3.0] - 2026-11-13

### Added
- Self-contained VSIX (`python tools/build_vsix.py`) and the command "Mittler: Setup".
- GPU 3D effects (moderngl) and Blender 3D clips.
- English and Japanese UI (default: English), VS Code theme colors, and a "+ New" project dialog.

### Changed
- Projects no longer store absolute paths; per-machine values live in the project's `.mittler/` folder.

## Earlier development - 2026-10

- Timeline editor as a VS Code custom editor for `*.cut.json`, with a Python rendering engine and per-project effect code in `effects/*.py`.
- Tracks for video, images, audio, music, text-to-speech dialogue, subtitles (including ASS), effects, metadata, and planned shots (start/end frame, image generation, video generation, takes, adoption).
- Speed curves and automatic beat matching, per-cut color desk and per-clip color, snapping, on-screen annotations handed to the agent, draft export, master export (upscaling and frame interpolation), and export with loudness normalization.
- Editor state (`.mittler/state.json`, current frame) shared with the agent through a prompt hook.
