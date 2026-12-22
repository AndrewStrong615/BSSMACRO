# BSSMacro live frames (data only, not for merging)

Game frames and labels from live macro runs on 2026-12-21, for offline token-model work.

- `labels/real/` - the 34 hand-labelled frames (1280x764 JPEG) with YOLO labels;
  `held_out.txt` lists the 9 held-out (val) images; `data.yaml` has the class names.
- `model/` - round-1 token model: `tokens.onnx`, `tokens.json`, `tokens.txt`, `best.pt`.
- `icons/` - token icons used for synthetic data.
- `frames/spread/` - 221 full-size gather frames (2560x1529, JPEG q90), about 13 per field over all 17 fields.
- `frames/sequences/` - six runs of 30 consecutive frames, 1 s apart (clover, stump, cactus, pine tree,
  mountain top, dandelion).
- `frames/manifest.json` - field, run and wall-clock time (HHMMSS) of each frame; sequences with from/to times.
- `runs/` - macro logs and settings for the AI runs these frames come from.

The chat was closed in every frame (checked); nothing was blacked out. Other players' names on hives
and in-world boards can show.
