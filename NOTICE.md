# Notices

Arx Clips Local is licensed under the GNU Affero General Public License v3.0 (see `LICENSE`).

## SupoClip

Parts of this program are adapted from SupoClip by FujiwaraChoki,
https://github.com/FujiwaraChoki/supoclip, taken from its AGPL-3.0 release
(commit 8b8c68340b1b1239796ef5ecf6aa905fbab3f2fd, October 27 2026) through
Arx Sable's fork, Arx Clips: https://github.com/Oscar-G13/arxsable-clips.

Adapted parts:
- `arxclips/prompts.py`: clip-finding rules, virality rubric and rerank rules
- `arxclips/emoji_map.py`: emoji keyword map (from `emoji_captions.py`)
- `arxclips/face_detection.py`: YuNet face detection wrapper
- `arxclips/framing.py`: SmoothDamp crop path and scene-cut rule

SupoClip releases after that commit use a different, noncommercial license.
No code from those releases is used here.

## Bundled assets

- YuNet face detection model (`face_detection_yunet_2023mar.onnx`), OpenCV Zoo, Apache License 2.0 (`arxclips/assets/models/LICENSE-yunet`)
- Anton and Archivo Black fonts, SIL Open Font License 1.1 (`arxclips/assets/fonts/*-OFL.txt`)
- Noto Color Emoji font, SIL Open Font License 1.1 (`arxclips/assets/fonts/NotoColorEmoji-OFL.txt`)
- Self-test sample picture: astronaut portrait (Eileen Collins), NASA, public domain, as shipped with scikit-image
- Self-test voice: generated with eSpeak NG
