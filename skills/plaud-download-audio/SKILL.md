---
name: plaud-download-audio
description: |
  Get the original audio file back out of Plaud — the recording itself, not its
  transcript. Use when the user wants the audio to archive, to edit, to feed to
  another tool, or to transcribe again with a different engine: "download the
  audio from that meeting", "get me the original recording", "把那次錄音的音檔抓下來",
  "我要原始音檔", "export the audio so I can re-transcribe it". This is the
  recording as captured, not any of the things Plaud derived from it — not the
  subtitles, not a document, not a summary. Uses the official CLI or an
  authorized Plaud MCP download. Saves the audio locally while the link is valid.
  Also triggers in the languages Plaud localises for (its own hreflang list):
  "Originalaufnahme herunterladen", "descargar el audio original", "télécharger l'audio original", "元の音声をダウンロード", "scarica l'audio originale", "originele audio downloaden", "baixar o áudio original", "tải âm thanh gốc", "ดาวน์โหลดเสียงต้นฉบับ", "muat turun audio asal", "تنزيل الصوت الأصلي".
---

# Plaud Download Audio — get the recording itself back

Use the source the user selected. When available for the intended account,
the CLI can download audio without passing a link through the conversation.
V2 can retrieve download metadata separately from text. On Portal,
`get_file` can include the entire transcript (140,970 characters in one
measured response), so explain that cost first.

## Temporary links

`plaud audio` does not return a file. It returns a **presigned S3 URL**. Plaud's own
tools say it expires in 24 hours (the CLI prints "This URL expires in 24 hours."), but
the URL carries its own lifetime, `X-Amz-Expires=3600`: one hour. Measured 2026-10-15,
CLI 0.3.14, on the ten newest recordings: all ten say 3600, and a link kept for 4 h 37 min
was refused with HTTP 403 (when it stopped working between those two was not measured).
Use it immediately. Check V2 `download_expires_at` where provided and do not infer a fixed lifetime.

```
Audio Download URL:
https://<bucket>.s3-accelerate.amazonaws.com/<path>.<ogg or mp3>?X-Amz-…&X-Amz-Expires=3600&…
Note: This URL expires in 24 hours.
```

**Never store that URL.** Not in the cache, not in a note, not in a manifest.
A stored URL works when you test it and fails silently an hour or so later, which is the
worst failure shape there is — the link looks fine and the download 403s.

Download immediately, or fetch a fresh URL each time. Those are the only two
correct patterns.

## Find and authorize the recording

Use the name lookup in `plaud-download`. Check the selected account,
workspace, recording name and date, and ask about ambiguous matches. A
cache hit cannot verify current permission. The CLI and MCP have separate
logins. Check the selected route before touching any link.

Follow only an explicit account-version or retirement redirect naming a
visible replacement on the same authorization. Stop on a generic
`PERMISSION_DENIED` or revocation. For `AUTH_REQUIRED` or `[AUTH_FAILED]`,
use `plaud-login` for the affected connection. Never switch accounts or tools
to bypass a failure.

## Fetching

Before using a recording ID in a command, require a full match of
`[A-Za-z0-9][A-Za-z0-9._-]{0,127}`. An ID is one token of ASCII letters, digits,
`.`, `_` and `-`, at most 128 characters, that starts with a letter or a digit.
Both `of_` and `f_` occur. Reject unsafe IDs and tell the user what was skipped.
Keep names, content IDs, node IDs and all other Plaud text off the command line.

**CLI.** The command below expects one signed HTTPS link on its own line.
It feeds the link to curl over standard input with redirects disabled.
Keep shell tracing off. Use the selected recording ID for `<file_id>`.

```bash
(
  set +x
  set -eu
  umask 077
  reply=$(plaud audio "<file_id>")
  url=$(printf '%s\n' "$reply" | sed -n '/^https:\/\//p')
  case "$url" in
    ''|*[[:space:][:cntrl:]]*|*\"*|*\\*) echo "Expected one audio URL" >&2; exit 1 ;;
  esac
  audio_path=${url%%\?*}
  ext=$(printf '%s' "${audio_path##*.}" | tr 'A-Z' 'a-z')
  case "$ext" in ogg|mp3|m4a|wav|opus|aac|flac) ;; *) ext=audio ;; esac
  dest="${PLAUD_CACHE_DIR:-$HOME/.plaud-connector/cache}/audio"
  mkdir -p "$dest"
  tmp=$(mktemp "$dest/.incoming-XXXXXXXX")
  trap 'rm -f "$tmp"' EXIT
  http_code=$(printf 'url = "%s"\n' "$url" | curl -q --config - --globoff --proto '=https' \
    -fs --max-time 600 -o "$tmp" -w '%{http_code}')
  [ "$http_code" = 200 ] && [ -s "$tmp" ] || exit 1
  mv "$tmp" "$dest/<file_id>.$ext"
  wc -c "$dest/<file_id>.$ext"
)
```

**MCP.** Use `get_recording(file_id, include_downloads=true)` on V2. Verify
`metadata.file_id`, then select the original `AUDIO` object in `contents`.
A transcoded copy is a separate choice. Check `download_available` and read
`download_url` for the selected object. Inline text availability is unrelated.
Audio needs the `file-audio` grant. Private share-link reads cannot download
audio. With Portal, use the recording's `get_file` and its `presigned_url`.

Use a trusted host download facility that can save the selected HTTPS link
directly and privately, without Plaud credentials, shell interpolation,
logging or storing the URL. If unavailable, stop and report that limitation.
Never paste the link into a terminal command or pass it to a third party.
Use the destination below. Derive a safe extension from the URL path or
save as `.audio` when the format is unknown.

Report success only after verifying the nonempty local file. Give its path
and size. On expiry, obtain a fresh link from the same authorized inventory.
A permission refusal stops the operation and invalidates use of old links.

## Where it lands, and why not the repo

Audio goes in the cache directory, never in the repository. Original recordings
are third-party content — other people's voices — and this repo's rule is that
raw recordings stay local. `.gitignore` lists the audio extensions this skill can
write (and `.audio`, the fallback above); do not `git add -f` around it.

If the user asks for the file somewhere specific (Desktop, a project folder),
put it there instead. That is their filesystem and their call.

## Re-transcribing with a different engine

Having the audio makes it possible to run a different ASR over it — `bestasr`
is one option if installed. Ask before starting any transcription.

**State the result honestly.** Without a ground-truth transcript there is no
accuracy number, so the claim you can make is *"here is what a different engine
heard"*, never *"this one is more accurate"*. If a name or a term comes out
right that Plaud got wrong, say that — one observed difference is a fact. A
general claim of higher accuracy is not, and this plugin does not make it.

For correcting Plaud's own transcript rather than replacing it, use
`plaud-proofread` — corrections land beside the original and searches mark them
`[corrected]`.

## Failure modes

| Symptom | Cause |
|---|---|
| `plaud: command not found` | Offer the authorized MCP path after confirming account and context cost |
| `[AUTH_FAILED]` | Use `plaud-login` for the CLI |
| Download 403s | Stop. Check permission and expiry before requesting a new link |
| No URL in output | No available audio link. The processing state is unknown |
