"""Video I/O for the engine: probe, decode to YUV420 planes, encode matching the source.

We composite directly in YUV420 planes so every pixel we do not touch goes back to the
encoder bit-identical to the decoded source (no RGB round trip anywhere outside a patch).
"""
from __future__ import annotations

import json
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np


# ---------------------------------------------------------------- probe

def probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True).stdout
    d = json.loads(out)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    fps = Fraction(v.get("avg_frame_rate") or v["r_frame_rate"])
    if fps == 0:
        fps = Fraction(v["r_frame_rate"])
    duration = float(d["format"].get("duration") or v.get("duration") or 0)
    nb = int(v.get("nb_frames") or 0) or int(round(duration * float(fps)))
    return {
        "path": str(path),
        "width": int(v["width"]), "height": int(v["height"]),
        "fps_num": fps.numerator, "fps_den": fps.denominator, "fps": float(fps),
        "nb_frames": nb, "duration": duration,
        "codec": v.get("codec_name"), "profile": v.get("profile"), "level": v.get("level"),
        "pix_fmt": v.get("pix_fmt"),
        "color_range": v.get("color_range") or "tv",
        "color_space": v.get("color_space") or "bt709",
        "color_transfer": v.get("color_transfer") or "bt709",
        "color_primaries": v.get("color_primaries") or "bt709",
        "chroma_location": v.get("chroma_location") or "left",
        "v_bitrate": int(v.get("bit_rate") or 0),
        "has_audio": a is not None,
        "audio_codec": a.get("codec_name") if a else None,
        "a_sample_rate": int(a.get("sample_rate") or 0) if a else 0,
        "a_channels": int(a.get("channels") or 0) if a else 0,
        "a_bitrate": int(a.get("bit_rate") or 0) if a else 0,
    }


def x264_settings(path: Path) -> dict:
    """Parse the x264 SEI options string if the source was encoded by x264 (crf, keyint, bframes...)."""
    with open(path, "rb") as f:
        blob = f.read(4_000_000)
    i = blob.find(b"x264 - core")
    if i < 0:
        return {}
    s = blob[i:i + 3000].split(b"\x00")[0].decode("latin1", "ignore")
    opts = {}
    if "options:" in s:
        for kv in s.split("options:")[1].split():
            if "=" in kv:
                k, val = kv.split("=", 1)
                opts[k] = val
    return opts


# ---------------------------------------------------------------- decode

def iter_yuv(path: Path, width: int, height: int, start_frame: int = 0, n_frames: int | None = None):
    """Yield (Y, U, V) uint8 planes for every frame (yuv420p)."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0"]
    vf = []
    if start_frame:
        vf.append(f"select=gte(n\\,{start_frame})")
    if vf:
        cmd += ["-vf", ",".join(vf), "-fps_mode", "passthrough"]
    if n_frames is not None:
        cmd += ["-frames:v", str(n_frames)]
    cmd += ["-f", "rawvideo", "-pix_fmt", "yuv420p", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10 ** 8)
    ys, cs = width * height, (width // 2) * (height // 2)
    fs = ys + 2 * cs
    try:
        while True:
            b = p.stdout.read(fs)
            if len(b) < fs:
                break
            a = np.frombuffer(b, np.uint8)
            yield (a[:ys].reshape(height, width),
                   a[ys:ys + cs].reshape(height // 2, width // 2),
                   a[ys + cs:].reshape(height // 2, width // 2))
    finally:
        p.stdout.close()
        p.wait()


def read_frame_yuv(path: Path, index: int, width: int, height: int):
    for planes in iter_yuv(path, width, height, start_frame=index, n_frames=1):
        return [x.copy() for x in planes]
    raise ValueError(f"frame {index} not found in {path}")


# ---------------------------------------------------------------- encode

PCM_EXT = {".wav", ".flac", ".aif", ".aiff"}


def aac_encoder() -> str:
    """AudioToolbox AAC on macOS (better than ffmpeg's native aac at the same bitrate)."""
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        return "aac_at" if " aac_at " in out else "aac"
    except Exception:  # noqa: BLE001
        return "aac"


def audio_args(audio_from: Path, info: dict) -> list[str]:
    """Copy compressed source audio untouched; encode new PCM audio to AAC at the source's bitrate."""
    if Path(audio_from).suffix.lower() not in PCM_EXT:
        return ["-c:a", "copy"]
    br = int(info.get("a_bitrate") or 192000)
    return ["-c:a", aac_encoder(), "-b:a", f"{max(128, round(br / 1000))}k"]


class YuvWriter:
    """Encode yuv420p frames with settings that mirror the source; copy the original audio untouched."""

    def __init__(self, out: Path, info: dict, audio_from: Path | None = None, crf: float | None = None,
                 preset: str = "slow", x264: dict | None = None):
        self.info = info
        x264 = x264 or {}
        if crf is None:
            # Match the source's own CRF when known; never go worse than 16 (we are a 2nd generation).
            crf = min(float(x264.get("crf", 16)), 16.0)
        keyint = x264.get("keyint", "250")
        bframes = x264.get("bframes", "3")
        cs = info["color_space"] if info["color_space"] not in ("unknown", "reserved") else "bt709"
        prim = info["color_primaries"] if info["color_primaries"] not in ("unknown", "reserved") else "bt709"
        trc = info["color_transfer"] if info["color_transfer"] not in ("unknown", "reserved") else "bt709"
        rng = info["color_range"] if info["color_range"] in ("tv", "pc") else "tv"
        # Tag the raw input with the source's color properties: new ffmpeg negotiates colorspace in the
        # filter graph and would otherwise silently convert (we measured a +4.8 luma shift without this).
        color = ["-colorspace", cs, "-color_primaries", prim, "-color_trc", trc, "-color_range", rng]
        cmd = ["ffmpeg", "-v", "error", "-y",
               "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{info['width']}x{info['height']}",
               "-r", f"{info['fps_num']}/{info['fps_den']}", *color, "-i", "-"]
        if audio_from is not None and (info.get("has_audio") or Path(audio_from).suffix.lower() in PCM_EXT):
            cmd += ["-i", str(audio_from), "-map", "0:v:0", "-map", "1:a:0?", *audio_args(audio_from, info)]
        cmd += ["-c:v", "libx264", "-preset", preset, "-crf", f"{crf:g}",
                "-profile:v", "high", "-pix_fmt", "yuv420p",
                "-x264-params", f"keyint={keyint}:min-keyint=25:bframes={bframes}:scenecut=40",
                *color,
                "-chroma_sample_location", info.get("chroma_location", "left"),
                "-movflags", "+faststart", str(out)]
        self.cmd = cmd
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def write(self, Y: np.ndarray, U: np.ndarray, V: np.ndarray):
        self.p.stdin.write(np.ascontiguousarray(Y, np.uint8).tobytes())
        self.p.stdin.write(np.ascontiguousarray(U, np.uint8).tobytes())
        self.p.stdin.write(np.ascontiguousarray(V, np.uint8).tobytes())

    def close(self):
        self.p.stdin.close()
        rc = self.p.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg encode failed ({rc}): {' '.join(self.cmd)}")


# ---------------------------------------------------------------- color (BT.709, limited range)

_KR, _KB = 0.2126, 0.0722
_KG = 1 - _KR - _KB


def rgb_to_yuv444(rgb: np.ndarray):
    """uint8/float RGB (0..255) -> float Y, U, V (limited range, BT.709), full resolution."""
    x = rgb.astype(np.float32) / 255.0
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    ey = _KR * r + _KG * g + _KB * b
    cb = (b - ey) / (2 * (1 - _KB))
    cr = (r - ey) / (2 * (1 - _KR))
    return 16 + 219 * ey, 128 + 224 * cb, 128 + 224 * cr


def yuv444_to_rgb(Y, U, V) -> np.ndarray:
    ey = (np.asarray(Y, np.float32) - 16) / 219
    cb = (np.asarray(U, np.float32) - 128) / 224
    cr = (np.asarray(V, np.float32) - 128) / 224
    r = ey + 2 * (1 - _KR) * cr
    b = ey + 2 * (1 - _KB) * cb
    g = (ey - _KR * r - _KB * b) / _KG
    return np.clip(np.stack([r, g, b], -1) * 255 + 0.5, 0, 255).astype(np.uint8)


def up2(c: np.ndarray, shape) -> np.ndarray:
    """Chroma 2x upsample to luma size (bilinear)."""
    import cv2
    return cv2.resize(np.asarray(c, np.float32), (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)


def down2(c: np.ndarray) -> np.ndarray:
    """Luma-res plane -> chroma-res plane (2x2 box average)."""
    c = np.asarray(c, np.float32)
    h, w = c.shape[0] // 2 * 2, c.shape[1] // 2 * 2
    c = c[:h, :w]
    return 0.25 * (c[0::2, 0::2] + c[1::2, 0::2] + c[0::2, 1::2] + c[1::2, 1::2])


def yuv420_to_rgb(Y, U, V) -> np.ndarray:
    return yuv444_to_rgb(Y, up2(U, Y.shape), up2(V, Y.shape))


def rgb_to_yuv420(rgb: np.ndarray):
    y, u, v = rgb_to_yuv444(rgb)
    return y, down2(u), down2(v)


def to_u8(x) -> np.ndarray:
    return np.clip(np.asarray(x, np.float32) + 0.5, 0, 255).astype(np.uint8)
