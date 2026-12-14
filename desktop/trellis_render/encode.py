"""ffmpeg discovery and encoding (raw-frame pipe or image sequence)."""
from __future__ import annotations

import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

CODECS = {"h264": "libx264", "h265": "libx265"}


class EncodeError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which("ffmpeg")
        if not exe:
            raise EncodeError("ffmpeg not found: install imageio-ffmpeg (pip) or put ffmpeg on PATH")
        return exe


@lru_cache(maxsize=None)
def _ffmpeg_list(kind: str) -> str:
    return subprocess.run([ffmpeg_exe(), "-hide_banner", f"-{kind}"], capture_output=True,
                          text=True, errors="replace").stdout


def check_support(codec: str, minterpolate: bool = False) -> None:
    enc = CODECS[codec]
    if f" {enc} " not in _ffmpeg_list("encoders"):
        raise EncodeError(f"{ffmpeg_exe()} has no {enc} encoder (needed for --codec {codec}); "
                          f"use another --codec or an ffmpeg build with {enc}")
    if minterpolate and " minterpolate " not in _ffmpeg_list("filters"):
        raise EncodeError(f"{ffmpeg_exe()} lacks the minterpolate filter needed for --interpolate")


def _output_args(out: Path, fps: float, codec: str, crf: int, vfilter: Optional[str],
                 comment: str) -> List[str]:
    args = []
    if vfilter:
        args += ["-vf", vfilter]
    args += ["-c:v", CODECS[codec], "-preset", "slow", "-crf", str(crf), "-pix_fmt", "yuv420p"]
    if codec == "h265":
        args += ["-tag:v", "hvc1", "-x265-params", "log-level=error"]
    args += ["-r", f"{fps:g}", "-movflags", "+faststart", "-metadata", f"comment={comment}", str(out)]
    return args


class PipeEncoder:
    """Stream bgr24 frames to ffmpeg's stdin."""

    def __init__(self, out: Path, size: Tuple[int, int], in_fps: float, out_fps: float, codec: str,
                 crf: int, vfilter: Optional[str] = None, comment: str = ""):
        w, h = size
        cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
               "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{in_fps:g}", "-i", "-"]
        cmd += _output_args(out, out_fps, codec, crf, vfilter, comment)
        self.cmd = cmd
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        self.count = 0

    def write(self, frame: np.ndarray) -> None:
        try:
            self.proc.stdin.write(np.ascontiguousarray(frame).tobytes())
        except (BrokenPipeError, OSError) as e:
            self.proc.wait()
            raise EncodeError(f"ffmpeg exited early (code {self.proc.returncode}): {' '.join(self.cmd)}") from e
        self.count += 1

    def close(self) -> None:
        self.proc.stdin.close()
        if self.proc.wait() != 0:
            raise EncodeError(f"ffmpeg failed (code {self.proc.returncode}): {' '.join(self.cmd)}")


def encode_sequence(pattern: Path, out: Path, fps: float, codec: str, crf: int, comment: str = "",
                    start_number: int = 1) -> None:
    """Encode an image sequence such as dir/%08d.jpg at ``fps``."""
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
           "-framerate", f"{fps:g}", "-start_number", str(start_number), "-i", str(pattern)]
    cmd += _output_args(out, fps, codec, crf, None, comment)
    if subprocess.run(cmd).returncode != 0:
        raise EncodeError(f"ffmpeg failed: {' '.join(cmd)}")
