"""«Выделение предмета» (stage 56): SAM 2.1 follows an object through a video from one point. AFO's hub runs it with
the engine's own Python (hub/torch_engines.py) - Python 3.10, PyTorch, sam2; the hub never imports it.

python -I select.py --check
python -I select.py --weights <sam2.1_hiera_large.pt> --frames <dir> --out <dir> --at <frame> --x <0..1> --y <0..1>

`--check`: PyTorch, sam2 and the card - a line of JSON, exit 3 when the card is not seen. (M3.3) A Mac's chip is
seen through MPS: SAM runs there in float32, as its own examples do there (its autocast is CUDA's). Else the frames of
`--frames` (000001.png...) come out into `--out` by the same names: the object as it is, the rest darkened (DIM);
with `--masks` (58) - its masks, one-channel PNGs: 255 the object, 0 the rest.
`--at` - the frame clicked, from 0; `--x`, `--y` - where, in shares of its width and height.
`--device cpu` (63.3б) - on the processor, the card not looked at at all: the hub's look at one frame before a video
is made - what the click picks, shown at once, while the card is someone else's.
`--more "x,y,1;x,y,0"` (63.3в) - further clicks on that frame: with 1 - another thing (or another part of it) to
pick too, an object of its own to SAM, all of them taken together in what comes out; with 0 - what is not the object:
taken away from each.

SAM holds a video's frames on the card (56.1: 244 frames of 832×480 - 4.8 GiB), so a long one is followed piece by
piece (PIECE frames): forward from the frame clicked - each piece from the masks the one before ended with -, then
back from it the same way (`tracked`). A piece's frames go to SAM as JPEGs named 0.jpg, 1.jpg... - the folder it
reads.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path

CONFIG = "configs/sam2.1/sam2.1_hiera_l.yaml"
PIECE = 120
DIM = 0.2
NAME = "%06d.png"


def device(torch) -> str:
    """Where SAM runs: an NVIDIA card (CUDA), else (M3.3) a Mac's chip (MPS); '' - neither."""
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else ""


def check() -> int:
    import sam2  # noqa: F401 - it is there
    import torch

    seen = device(torch)
    card = torch.cuda.get_device_name(0) if seen == "cuda" else "Apple MPS" if seen == "mps" else ""
    print(json.dumps({"torch": torch.__version__, "cuda": seen == "cuda", "mps": seen == "mps", "card": card}))
    return 0 if seen else 3


def more_of(said: str) -> list[tuple[float, float, bool]]:
    """(63.3в) `--more`'s clicks: "x,y,kept;x,y,kept" - shares of the frame, kept 1 (a thing to add) or 0 (not the
    object: to take away)."""
    return [(float(x), float(y), kept == "1") for x, y, kept in (one.split(",") for one in said.split(";") if one)]


def prompts_of(clicks: list[tuple[float, float, bool]], width: int, height: int) -> dict[int, list]:
    """(63.3в) What SAM is asked at the frame clicked, by the clicks in order - (x, y, kept), shares of the frame:
    {object: [(x, y, 1 | 0) in pixels]}. Each kept click is an object of its own, numbered from 1 - two things far
    apart are two masks, taken together afterwards; a click that takes away is every object's point «not this». One
    click - {1: [(x, y, 1)]}, as it always was."""
    spots = [(x * width, y * height, int(kept)) for x, y, kept in clicks]
    away = [spot for spot in spots if not spot[2]]
    return {thing: [spot, *away] for thing, spot in enumerate((s for s in spots if s[2]), start=1)}


def seen(found: dict) -> dict:
    """The objects of a frame that are seen in it: {object: its mask} without the empty ones."""
    return {thing: mask for thing, mask in found.items() if mask.any()}


def tracked(count: int, at: int, prompts: dict, follow, piece: int = PIECE) -> dict:
    """The objects followed through all `count` frames from frame `at`, a piece at a time: forward - each piece from
    the masks the one before ended with -, then back from the frame clicked the same way. `follow(first, end, start,
    prompts, reverse)` - SAM at one piece: {frame: {object: its mask}}. An object that is seen no more is not asked
    for in the next piece; none seen - that way ends. {frame: {object: its mask}}."""
    masks: dict = {}
    first, given = at, prompts
    while True:  # forward from the frame clicked
        end = min(first + piece, count)
        masks.update(follow(first, end, 0, given, False))
        given = seen(masks[end - 1])
        if end == count or not given:
            break
        first = end - 1
    end, given = at + 1, seen(masks[at])
    while end > 1 and given:  # and back from it
        first = max(0, end - piece)
        masks.update(follow(first, end, end - 1 - first, given, True))
        if first == 0:
            break
        end, given = first + 1, seen(masks[first])
    return masks


def follow(predictor, frames: Path, first: int, end: int, start: int, prompts: dict, reverse: bool) -> dict:
    """Frames first..end-1 of the video (from 0) followed from `start` (within the piece): `prompts` - {object: its
    points [(x, y, 1 | 0) in pixels] (`prompts_of`), or its mask}. {frame: {object: its mask}}."""
    import numpy as np
    from PIL import Image

    out = {}
    with tempfile.TemporaryDirectory() as folder:
        for k, n in enumerate(range(first, end)):
            Image.open(frames / (NAME % (n + 1))).convert("RGB").save(Path(folder) / f"{k}.jpg", quality=95)
        state = predictor.init_state(video_path=folder)
        for thing, prompt in prompts.items():  # every object is named before SAM goes through the piece
            if isinstance(prompt, list):
                points = np.array([spot[:2] for spot in prompt], dtype=np.float32)
                labels = np.array([spot[2] for spot in prompt], dtype=np.int32)
                predictor.add_new_points_or_box(state, frame_idx=start, obj_id=thing, points=points, labels=labels)
            else:
                predictor.add_new_mask(state, frame_idx=start, obj_id=thing, mask=prompt)
        for k, things, logits in predictor.propagate_in_video(state, start_frame_idx=start, reverse=reverse):
            out[first + k] = {int(thing): (logits[i, 0] > 0.0).cpu().numpy() for i, thing in enumerate(things)}
        predictor.reset_state(state)
    return out


def select(args: argparse.Namespace) -> int:
    on_card = args.device == "cuda"
    if not on_card:  # (63.3б) PyTorch is not to see the card at all: sam2 warms its tables on it when it does
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
    import numpy as np
    import torch
    from PIL import Image
    from sam2.build_sam import build_sam2_video_predictor

    frames, out = Path(args.frames), Path(args.out)
    count = len(list(frames.glob("*.png")))
    if count == 0 or not 0 <= args.at < count:
        print(f"no frame {args.at} of {count}")
        return 2
    # the card - on a Mac its chip (M3.3) -, or (63.3б) the processor asked for
    where = device(torch) if on_card else "cpu"
    if not where:
        print("no CUDA card and no MPS")
        return 3
    width, height = Image.open(frames / (NAME % 1)).size
    prompts = prompts_of([(args.x, args.y, True), *more_of(args.more)], width, height)
    predictor = build_sam2_video_predictor(CONFIG, args.weights, device=where)
    # half-precision is CUDA's; on a Mac's chip and on the processor sam2 works as it is (its own notebooks do the same)
    cast = torch.autocast("cuda", dtype=torch.bfloat16) if where == "cuda" else contextlib.nullcontext()
    with torch.inference_mode(), cast:
        masks = tracked(count, args.at, prompts,
                        lambda first, end, start, given, reverse: follow(predictor, frames, first, end, start, given,
                                                                         reverse))  # fmt: skip
    out.mkdir(parents=True, exist_ok=True)
    shown = 0
    for n in range(count):
        found = list(masks.get(n, {}).values())  # (63.3в) the frame's objects taken together
        mask = np.logical_or.reduce(found) if found else None
        if args.masks:  # (58) the masks themselves: white the object, black the rest
            empty = mask is None or not mask.any()
            shown += 0 if empty else 1
            made = np.zeros((height, width), np.uint8) if empty else (mask * 255).astype(np.uint8)
            Image.fromarray(made, "L").save(out / (NAME % (n + 1)))
            continue
        frame = np.asarray(Image.open(frames / (NAME % (n + 1))).convert("RGB")).astype(np.float32)
        if mask is None or not mask.any():
            made = frame * DIM
        else:
            made = np.where(mask[..., None], frame, frame * DIM)
            shown += 1
        Image.fromarray(made.astype(np.uint8)).save(out / (NAME % (n + 1)))
    print(json.dumps({"frames": count, "shown": shown}))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--weights")
    parser.add_argument("--frames")
    parser.add_argument("--out")
    parser.add_argument("--at", type=int, default=0)
    parser.add_argument("--x", type=float, default=0.5)
    parser.add_argument("--y", type=float, default=0.5)
    parser.add_argument("--masks", action="store_true")  # (58) the masks, for «Заменить предмет», «Заменить фон»
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")  # (63.3б) cpu: a look at one frame
    parser.add_argument("--more", default="")  # (63.3в) further clicks on that frame: "x,y,1;x,y,0" (`more_of`)
    args = parser.parse_args()
    return check() if args.check else select(args)


if __name__ == "__main__":
    sys.exit(main())
