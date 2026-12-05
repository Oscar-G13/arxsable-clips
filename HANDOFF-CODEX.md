# Hand-off: install and verify Arx Clips Local on ArxSablePC

You are Codex on **hermes**. Do every step below yourself. Do not ask Oscar to run anything.
Finish with the report in section 10.

## 0. What you are installing

- App: Arx Clips Local 1.0.0, a local web app that turns long videos or links into scored 9:16 clips.
- Source: private repo `https://github.com/Oscar-G13/arx-clips-local`, branch `main`. Section 0b creates it from the old public branch first.
- Target: **ArxSablePC**, Windows 11, RTX 3070 Ti 8 GB, 32 GB RAM, Windows user `oscar`.
- Install folder on the PC: `C:\Users\oscar\arx-clips-local`
- Data folder on the PC: `C:\Users\oscar\ArxClips` (library, clips, exports, logs)
- Private tools: `C:\Users\oscar\AppData\Local\ArxClips\tools` (uv, ffmpeg with NVENC, Deno)
- The installer changes nothing system-wide: no PATH, firewall, registry, service or autostart changes. The app listens on 127.0.0.1:8765 only.

Rules for this job:
- Never print, log or commit an API key. Move keys only in a file with 600 permissions and delete your temp copy right after.
- Do not enable autostart (`-AutoStart`) unless Oscar asks for it.
- Do not change firewall, driver, Windows Update or power settings.
- Do not install anything on the PC beyond what `install.ps1` installs.
- If a step fails twice the same way, stop, and report what failed with the log lines.
- Never make `Oscar-G13/arx-clips-local` public, and never push this code to the public `Oscar-G13/arxsable-clips` fork. In that fork, touch nothing but the one branch section 0b removes; its `main` is a different app.

## 0b. Make the code private (do this first)

The code sits on a public branch, `arx-clips-local`, of Oscar's public fork `Oscar-G13/arxsable-clips`. Move it to a private repo under his account, check the copy is complete, and only then remove the public branch. Use `gh` on hermes, which is signed in as Oscar.

```bash
gh api user --jq .login
```

Pass: prints `Oscar-G13`. If it prints anything else or errors, stop here and report it; do not sign in to another account.

Create the private repo (skipped if it already exists):

```bash
gh api repos/Oscar-G13/arx-clips-local --jq .private 2>/dev/null || gh repo create Oscar-G13/arx-clips-local --private --description "Arx Clips Local: 9:16 clip engine for ArxSablePC"
```

```bash
gh api repos/Oscar-G13/arx-clips-local --jq .private
```

Pass: prints `true`. If it prints `false`, run this, then check again:

```bash
gh repo edit Oscar-G13/arx-clips-local --visibility private --accept-visibility-change-consequences
```

Note the fork's `main` so you can prove it was left alone:

```bash
export FORK_MAIN=$(gh api repos/Oscar-G13/arxsable-clips/git/ref/heads/main --jq .object.sha) && echo "$FORK_MAIN"
```

Check the public branch is still there:

```bash
gh api repos/Oscar-G13/arxsable-clips/git/ref/heads/arx-clips-local --jq .object.sha
```

If that prints `Not Found`, an earlier run already removed it. Then run only the `gh repo clone` command under "Verify the private copy" and `git -C /tmp/arx-priv log -1 --format="%s"`; pass if the message starts with `Hand-off: move the code to a private repo` (or a later commit), and go on to section 1.

Copy the branch, with its full history, into the private repo as `main`:

```bash
rm -rf /tmp/arx-pub && git clone --single-branch -b arx-clips-local https://github.com/Oscar-G13/arxsable-clips.git /tmp/arx-pub
```

```bash
git -C /tmp/arx-pub -c credential.helper= -c 'credential.helper=!gh auth git-credential' push https://github.com/Oscar-G13/arx-clips-local.git arx-clips-local:refs/heads/main
```

If the push is rejected because the private repo already has different commits, stop and report it. Do not force-push.

### Verify the private copy

```bash
rm -rf /tmp/arx-priv && gh repo clone Oscar-G13/arx-clips-local /tmp/arx-priv
```

```bash
echo "public  $(git -C /tmp/arx-pub rev-parse HEAD) $(git -C /tmp/arx-pub rev-list --count HEAD)"; echo "private $(git -C /tmp/arx-priv rev-parse HEAD) $(git -C /tmp/arx-priv rev-list --count HEAD)"; git -C /tmp/arx-priv log -1 --format="%s"
```

```bash
diff -r -x .git /tmp/arx-pub /tmp/arx-priv && ls /tmp/arx-priv/scripts/windows/install.ps1 /tmp/arx-priv/HANDOFF-CODEX.md /tmp/arx-priv/uv.lock /tmp/arx-priv/samples/selftest.mp4 && echo TREES-MATCH
```

Pass, all three: the public and private lines show the same commit hash and the same count (4 or more), the last commit message starts with `Hand-off: move the code to a private repo`, and the last command ends with `TREES-MATCH`. If any of these fails, stop here, leave the public branch alone, and report it.

### Remove the public branch

Only after every check above passed:

```bash
gh api -X DELETE repos/Oscar-G13/arxsable-clips/git/refs/heads/arx-clips-local
```

```bash
gh api repos/Oscar-G13/arxsable-clips/branches --jq '.[].name'; echo "main now $(gh api repos/Oscar-G13/arxsable-clips/git/ref/heads/main --jq .object.sha), was $FORK_MAIN"
```

Pass: `arx-clips-local` is not in the list, and the two `main` hashes are the same.

```bash
rm -rf /tmp/arx-pub
```

## 1. SSH to ArxSablePC

Find the host entry and key on hermes:

```bash
grep -n -i -A6 "arxsable" ~/.ssh/config
```

```bash
ls -la ~/.ssh | grep -i "hermes-lan"
```

Set `PC` to whatever works, in this order: the `Host` alias from `~/.ssh/config`, else `-i ~/.ssh/hermes-lan oscar@ArxSablePC`, else `-i ~/.ssh/hermes-lan oscar@ArxSablePC.local`.

```bash
export PC="ArxSablePC"
```

Windows OpenSSH may default to `cmd.exe`, which breaks PowerShell quoting. Always send PowerShell as an encoded command with this helper (paste it into your shell once):

```bash
winps() { local s; s=$(printf '%s' "$1" | iconv -f UTF-8 -t UTF-16LE | base64 -w0); ssh $PC "powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand $s"; }
```

Check the connection and the GPU:

```bash
winps '$env:USERNAME; (Get-CimInstance Win32_OperatingSystem).Caption; nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader'
```

Pass: prints `oscar`, a Windows 11 caption and `NVIDIA GeForce RTX 3070 Ti, <driver>, 8192 MiB`. If the driver major version is below 528, report that and stop; do not update the driver yourself. Between 528 and 569 carry on, and note it in the report (GPU Whisper works, NVENC may fall back to CPU encoding).

## 2. Get the code onto the PC

The repo is private, so clone it on hermes (where `gh` is signed in) and copy a zip to the PC. The PC needs no GitHub sign-in.

```bash
rm -rf /tmp/arx-clips-local && gh repo clone Oscar-G13/arx-clips-local /tmp/arx-clips-local
```

```bash
cd /tmp/arx-clips-local && git log -1 --format="%h %s" && git archive --format=zip -o /tmp/arx-clips-local.zip HEAD
```

```bash
scp /tmp/arx-clips-local.zip $PC:arx-clips-local.zip
```

```bash
winps '$d="C:\Users\oscar\arx-clips-local"; New-Item -ItemType Directory -Force $d | Out-Null; Expand-Archive -Force "$HOME\arx-clips-local.zip" $d; Remove-Item "$HOME\arx-clips-local.zip"; Get-ChildItem $d | Select-Object -ExpandProperty Name'
```

```bash
rm -f /tmp/arx-clips-local.zip
```

Pass: the folder lists `arxclips`, `scripts`, `samples`, `pyproject.toml`, `uv.lock`, `HANDOFF-CODEX.md`. An existing `.env` and `.venv` in that folder are kept.
Write down the commit hash; it goes in the report.

## 3. API keys

Find Oscar's keys on hermes without printing them. Look in this order and stop at the first hit for each key:
the current environment, `~/.bashrc`, `~/.profile`, `~/.zshrc`, `~/.config/` env files, and `.env` files in project folders under `~`.

```bash
for k in ANTHROPIC_API_KEY OPENAI_API_KEY; do if [ -n "${!k}" ]; then echo "$k: in environment"; fi; done
```

```bash
grep -rIl --exclude-dir={node_modules,.git,.venv,venv} -E "^(export )?(ANTHROPIC_API_KEY|OPENAI_API_KEY)=.+" ~ 2>/dev/null | head -20
```

Build the PC's `.env` in a private temp file. Fill `A` and `O` from what you found (leave a value empty if that key doesn't exist):

```bash
umask 077 && A="" && O="" && printf '# Arx Clips Local settings\nANTHROPIC_API_KEY=%s\nOPENAI_API_KEY=%s\nARXCLIPS_LLM_PROVIDER=auto\nARXCLIPS_ANTHROPIC_MODEL=claude-opus-5-5\nARXCLIPS_WHISPER_MODEL=large-v3\nARXCLIPS_WHISPER_DEVICE=auto\nARXCLIPS_PORT=8765\n' "$A" "$O" > /tmp/arxclips.env
```

```bash
scp /tmp/arxclips.env $PC:arx-clips-local/.env && shred -u /tmp/arxclips.env
```

If an `.env` already exists on the PC with keys in it, keep it: the installer only adds `ARXCLIPS_TOOLS_DIR` and never removes keys. If no key exists anywhere, carry on: the app falls back to built-in rules and the report says so.

## 4. Install

This takes 10 to 25 minutes on the first run (Python packages about 1.5 GB, Whisper large-v3 about 3 GB). Give the command a long timeout and don't interrupt it.

```bash
winps 'Set-Location C:\Users\oscar\arx-clips-local; powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows\install.ps1; "EXIT=$LASTEXITCODE"'
```

Pass: `EXIT=0`, and the last JSON line has `"result":"PASS"` with `gpu`, `uv`, `ffmpeg`, `deno`, `env`, `python`, `whisper` and `shortcut` all `ok`.
The full log is `C:\Users\oscar\ArxClips\logs\install.log`. Read it on failure:

```bash
winps 'Get-Content C:\Users\oscar\ArxClips\logs\install.log -Tail 60'
```

The script is safe to rerun after fixing a cause.

## 5. Doctor

```bash
winps 'C:\Users\oscar\arx-clips-local\.venv\Scripts\arxclips.exe doctor'
```

Pass, all of:
- `cuda_devices` is 1 or more
- `nvenc` is true and `encoder` is `h264_nvenc`
- `ffmpeg_path` points inside `AppData\Local\ArxClips\tools\ffmpeg`
- `deno` is a path
- `anthropic_key` is true (or `openai_key` is true), unless section 3 found no key
- `yt_dlp` shows a version

If `cuda_devices` is 0 or NVENC is false while `nvidia-smi` works, the SSH session may not see the GPU the way the desktop does. Run the check inside Oscar's signed-in desktop session instead (section 8), then continue.

## 6. Self tests

Quick self test (bundled sample, no Whisper or language model, checks topic split, framing, captions, NVENC render):

```bash
winps 'C:\Users\oscar\arx-clips-local\.venv\Scripts\arxclips.exe selftest --quick --keep --report C:\Users\oscar\ArxClips\logs\selftest-quick.json'
```

Full self test (real Whisper large-v3 on CUDA, real language model, plus a 40-second link download). Find a current GTA 6 news video first:

```bash
winps 'C:\Users\oscar\arx-clips-local\.venv\Scripts\python.exe -m yt_dlp --flat-playlist -I 1 --print webpage_url "ytsearch1:GTA 6 news this week"'
```

```bash
export TESTURL="<the URL it printed>"
```

```bash
winps "C:\\Users\\oscar\\arx-clips-local\\.venv\\Scripts\\arxclips.exe selftest --keep --url '$TESTURL' --report C:\\Users\\oscar\\ArxClips\\logs\\selftest-full.json"
```

Pass for both: the last line reads `SELFTEST PASS`. Every `[PASS]` line must be there for: Transcript, Topic split, Clips found, Clips stay on one topic, Separate clips per subject, each Clip render (1080x1920 with audio), Face tracking, Own files: no tag or credit by default, Facecam split layout. In the full run also: CUDA for Whisper, NVENC encoder, Language model, Link download (with a non-empty credit). `WARN` lines are allowed; report them.

## 7. Real run from a link

Make clips from the first 10 minutes of the same video, the way Oscar will use it:

```bash
winps "C:\\Users\\oscar\\arx-clips-local\\.venv\\Scripts\\arxclips.exe run '$TESTURL' --start 0 --end 10:00 --max-clips 6"
```

Pass: prints `N clips in Xs` with N of 3 or more, each line has a score, a layout and a file path.
Then check every clip file:

```bash
winps 'Get-ChildItem C:\Users\oscar\ArxClips\jobs -Recurse -Filter *-c*.mp4 | Sort-Object LastWriteTime -Descending | Select-Object -First 6 | ForEach-Object { $ff = Join-Path $env:LOCALAPPDATA "ArxClips\tools\ffmpeg\bin\ffprobe.exe"; $j = & $ff -v error -select_streams v:0 -show_entries stream=width,height,codec_name:format=duration -of json $_.FullName | ConvertFrom-Json; "{0}  {1}x{2}  {3}  {4:N1}s" -f $_.Name, $j.streams[0].width, $j.streams[0].height, $j.streams[0].codec_name, [double]$j.format.duration }'
```

Pass: every clip is `1080x1920`, codec `h264`, duration between 15 and 60 seconds.

Pull two frames from the top-scored clip back to hermes and look at them:

```bash
winps '$c = Get-ChildItem C:\Users\oscar\ArxClips\jobs -Recurse -Filter *-c01.mp4 | Sort-Object LastWriteTime -Descending | Select-Object -First 1; $ff = Join-Path $env:LOCALAPPDATA "ArxClips\tools\ffmpeg\bin\ffmpeg.exe"; & $ff -v error -y -ss 3 -i $c.FullName -frames:v 1 "$HOME\arx-f1.png"; & $ff -v error -y -ss 12 -i $c.FullName -frames:v 1 "$HOME\arx-f2.png"'
```

```bash
scp $PC:arx-f1.png $PC:arx-f2.png /tmp/
```

Pass: vertical frame, the speaker's face (or the action) is in frame, yellow/white uppercase captions with a black outline in the lower third, `clip: @<creator>` top left, `GTA 6 AUTOPSY` top right.

Check the web app starts and answers, then stop it (a server started over SSH ends with the session anyway):

```bash
winps 'Set-Location C:\Users\oscar\arx-clips-local; powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows\start.ps1 -NoBrowser; (Invoke-WebRequest http://127.0.0.1:8765/api/health -UseBasicParsing).Content; powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows\stop.ps1'
```

Pass: prints `Arx Clips is running at http://localhost:8765` and a JSON health line with `"busy"` and `"provider"`.

### 7b. Monologue from a local file

Oscar also drops in his own talking-head monologues. Run the repo's talking-head sample as a local file with default options:

```bash
winps "C:\\Users\\oscar\\arx-clips-local\\.venv\\Scripts\\arxclips.exe run 'C:\\Users\\oscar\\arx-clips-local\\samples\\selftest.mp4' --max-clips 2"
```

Pass: prints `2 clips in Xs` (or 3), each with layout `face`.
Pull a frame from its top clip:

```bash
winps '$c = Get-ChildItem C:\Users\oscar\ArxClips\jobs -Recurse -Filter *-c01.mp4 | Sort-Object LastWriteTime -Descending | Select-Object -First 1; $ff = Join-Path $env:LOCALAPPDATA "ArxClips\tools\ffmpeg\bin\ffmpeg.exe"; & $ff -v error -y -ss 6 -i $c.FullName -frames:v 1 "$HOME\arx-mono.png"'
```

```bash
scp $PC:arx-mono.png /tmp/
```

Pass: the face is centered and in frame, captions in the lower third, and nothing in the top corners: no `GTA 6 AUTOPSY`, no `clip:` credit.

Then the same file with his own tag and credit text:

```bash
winps "C:\\Users\\oscar\\arx-clips-local\\.venv\\Scripts\\arxclips.exe run 'C:\\Users\\oscar\\arx-clips-local\\samples\\selftest.mp4' --max-clips 1 --brand 'OSCAR UNFILTERED' --credit 'Filmed by Oscar'"
```

Pull a frame the same way (rerun the frame command, then the scp). Pass: `Filmed by Oscar` top left, `OSCAR UNFILTERED` top right.

## 8. Fallback: run a check in Oscar's desktop session

Only if section 5 showed no CUDA or no NVENC over SSH. This runs the command in his signed-in session (he must be signed in; it runs hidden, nothing to click):

```bash
winps 'schtasks /Create /F /TN ArxClipsCheck /SC ONCE /ST 23:59 /RL LIMITED /IT /TR "cmd /c C:\Users\oscar\arx-clips-local\.venv\Scripts\arxclips.exe doctor > C:\Users\oscar\ArxClips\logs\doctor-desktop.json 2>&1"; schtasks /Run /TN ArxClipsCheck; Start-Sleep 25; Get-Content C:\Users\oscar\ArxClips\logs\doctor-desktop.json; schtasks /Delete /F /TN ArxClipsCheck'
```

Use the same pattern for the full self test if needed (change the `/TR` command, wait longer, read the report file). Delete the task afterwards as shown.

## 9. Common failures

| Symptom | Cause | Fix |
|---|---|---|
| `Could not load library cudnn_ops64_9.dll` or `CUDNN_STATUS_SUBLIBRARY_VERSION_MISMATCH` | cuDNN wheel not the pinned 9.10.2.21 | Rerun `install.ps1` (it uses the lock with `--frozen`). Never `uv lock --upgrade` on the PC. |
| `cublas64_12.dll not found` | `nvidia-cublas-cu12` missing | Rerun `install.ps1`; check `uv sync` lines in install.log |
| `No NVENC capable devices found`, `Driver does not support the required nvenc API version`, or doctor shows `encoder: libx264` | driver below 570, or SSH session | Use section 8 first. If the desktop session also shows libx264, report the driver version: clips still render, on the CPU, slower. Do not update the driver yourself. |
| YouTube `Sign in to confirm` or signature errors | yt-dlp out of date or Deno missing | `winps 'Set-Location C:\Users\oscar\arx-clips-local; & "$env:LOCALAPPDATA\ArxClips\tools\uv\uv.exe" pip install -U "yt-dlp[default]" --python .venv\Scripts\python.exe'` (if `uv` is on PATH use that instead) |
| Port 8765 busy | another program | add `ARXCLIPS_PORT=8766` to `.env` |
| `Language model: ... 401` | bad or expired key | report which key; do not hunt for other keys |

## 10. Report

Reply with this, filled in, and nothing else:

```
Arx Clips Local on ArxSablePC: PASS | FAIL
Private repo: Oscar-G13/arx-clips-local private <yes/no>; copy verified <yes/no>; public branch removed <yes/no>; fork main unchanged <yes/no>
Commit: <hash> (private repo, main)
GPU: <name>, driver <version>, CUDA devices <n>, encoder <h264_nvenc|libx264>
Keys: anthropic <yes/no>, openai <yes/no>, model used <provider + model>
Install: <PASS/FAIL>, <minutes>
Quick self test: <PASS/FAIL>
Full self test: <PASS/FAIL>; warnings: <list or none>
Real run: <N> clips from <URL> in <seconds>s; all 1080x1920 h264 15-60 s: <yes/no>
Top clip: [score] <title> (<start>-<end>s, layout <layout>)
Frames: captions <ok/issue>, credit <ok/issue>, brand <ok/issue>, framing <ok/issue>
Monologue (local file): <N> clips, layout <face>, no tag or credit by default <yes/no>, own tag and credit shown <yes/no>
Desktop shortcut: <path>
Failures and what you tried: <none, or details with log lines>
```

## Updating later

Rerun section 2 (fresh clone of the private repo on hermes, zip to the PC), then section 4. Keys in `.env` are kept.
