"""Camera/player motion between 0.5 s frames, from static scenery.

For each pair of consecutive 2 fps frames: ORB features outside the HUD,
matched and fitted with a RANSAC similarity transform (rotation, scale,
shift). Particles and bees move on their own, so RANSAC keeps the largest
rigid group, which is normally the field, its edges and props.
  rot   - in-image rotation, deg (= camera yaw for a steep top-down camera)
  shift - image shift in px at 640 px width (walking, or yaw at a shallow pitch)
  scale - zoom change
Usage: python tools/pro_footage/camera_motion.py FRAMES_DIR OUT_JSON
(frames: ffmpeg -ss START -t DUR -i VIDEO -vf fps=2 DIR/tSSSS_%03d.jpg)
"""
import glob
import json
import sys

import cv2
import numpy as np

d, out = sys.argv[1], sys.argv[2]
files = sorted(glob.glob(d + "/*.jpg"))
W = 640
orb = cv2.ORB_create(2000, fastThreshold=12)
bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)


def _small(path):
    im = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    h = int(im.shape[0] * W / im.shape[1])
    return cv2.resize(im, (W, h), interpolation=cv2.INTER_AREA)


# HUD = pixels that hardly change over the whole clip (bars, buff icons, logs)
_stack = np.stack([_small(f) for f in files[:: max(1, len(files) // 80)]]).astype(np.float32)
HUD = (_stack.std(0) < 12).astype(np.uint8)
HUD = cv2.dilate(HUD, np.ones((9, 9), np.uint8))
del _stack


def feats(path):
    im = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    h = int(im.shape[0] * W / im.shape[1])
    im = cv2.resize(im, (W, h), interpolation=cv2.INTER_AREA)
    m = np.zeros_like(im)
    m[int(h * 0.12):int(h * 0.74), int(W * 0.04):int(W * 0.80)] = 255
    m[HUD > 0] = 0  # skip HUD panels and other static overlays
    return orb.detectAndCompute(im, m), h


rows = []
prev = None
prev_name = None
for f in files:
    (kp, des), h = feats(f)
    stretch = f.replace("\\", "/").split("/")[-1][:5]
    if prev is not None and prev_name == stretch and des is not None and prev[1] is not None:
        ms = bf.match(prev[1], des)
        if len(ms) >= 12:
            a = np.float32([prev[0][m.queryIdx].pt for m in ms])
            b = np.float32([kp[m.trainIdx].pt for m in ms])
            M, inl = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=3)
            if M is not None:
                n_in = int(inl.sum())
                rot = float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))
                sc = float(np.hypot(M[0, 0], M[1, 0]))
                # shift of the screen centre point
                cx, cy = W / 2, h / 2
                nx = M[0, 0] * cx + M[0, 1] * cy + M[0, 2]
                ny = M[1, 0] * cx + M[1, 1] * cy + M[1, 2]
                rows.append({"f": f.split("\\")[-1].split("/")[-1], "inl": n_in, "n": len(ms),
                             "rot": round(rot, 2), "scale": round(sc, 3),
                             "dx": round(float(nx - cx), 1), "dy": round(float(ny - cy), 1)})
            else:
                rows.append({"f": f, "inl": 0})
    prev, prev_name = (kp, des), stretch

good = [r for r in rows if r.get("inl", 0) >= 15]
rot = np.array([r["rot"] for r in good])
sh = np.array([np.hypot(r["dx"], r["dy"]) for r in good])
sc = np.array([r["scale"] for r in good])
yaw_rate = np.abs(rot) / 0.5
summary = {
    "pairs": len(rows), "good_pairs": len(good),
    "camera_turning_pct": round(100 * float((np.abs(rot) > 3).mean()), 1),
    "median_abs_yaw_deg_s_when_turning": round(float(np.median(yaw_rate[np.abs(rot) > 3])), 1) if (np.abs(rot) > 3).any() else 0,
    "yaw_total_deg_per_min": round(float(np.abs(rot).sum() / (len(good) * 0.5 / 60)), 0),
    "still_pct": round(100 * float(((np.abs(rot) <= 2) & (sh < 4)).mean()), 1),
    "median_shift_px_per_0.5s": round(float(np.median(sh)), 1),
    "zoom_changes": int((np.abs(sc - 1) > 0.05).sum()),
}
# yaw direction flips: sign changes among turning steps
sg = np.sign(rot[np.abs(rot) > 3])
summary["yaw_direction_flips_per_min"] = round(float((sg[1:] != sg[:-1]).sum() / (len(good) * 0.5 / 60)), 1)
json.dump({"summary": summary, "rows": rows}, open(out, "w"), indent=0)
print(json.dumps(summary))
