# Copyright (C) 2026 jpkrajewski

import tempfile
from pathlib import Path

from PIL import Image
from pydantic import BaseModel, ConfigDict

from ofmhelpers.media.ffmpeg import binary, run_log
from ofmhelpers.media.repurpose.checker.constants import checker_constants


class Sampled(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    times: list[float]
    images: list[Image.Image]


def sample(path: Path, fps: float, timeout_s: int) -> Sampled:
    step = checker_constants().step_share / fps
    with tempfile.TemporaryDirectory(prefix="checker_") as tmp:
        log = run_log(
            [
                binary("ffmpeg"),
                "-v",
                "info",
                "-i",
                str(path),
                "-vf",
                (
                    f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{step:.4f})',"
                    f"showinfo,scale={checker_constants().max_side}:{checker_constants().max_side}"
                    ":force_original_aspect_ratio=decrease"
                ),
                "-fps_mode",
                "vfr",
                str(Path(tmp) / "f_%05d.png"),
            ],
            timeout_s,
        )
        times = []
        for each_t in checker_constants().pts.findall(log):
            times.append(float(each_t))
        images = []
        for frame_path in sorted(Path(tmp).glob("f_*.png")):
            images.append(Image.open(frame_path).convert("RGB"))
    count = min(len(times), len(images))
    first = times[0] if times else 0.0
    times_2 = []
    for time in times[:count]:
        times_2.append(round(time - first, 3))
    return Sampled(
        times=times_2,
        images=images[:count],
    )
