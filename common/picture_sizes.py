"""A picture's size on the ladder (D55, 29.4б) - the hub draws by it, the window shows by it: a smaller size, another
model's size, as many pixels as came out here; the shape kept, each side on the models' grid."""

from __future__ import annotations

import math

SIDES = (256, 2048)  # a side, in pixels
GRID = 16  # FLUX's latent grid (8 × 2); SD's 8 divides it
CPU_PIXELS = 512 * 512  # on the processor no more: past it a picture takes minutes (29.1: FLUX.2-klein 512² - 92 s)
# a side of the model's own size (512 or 1024) and two shapes around it; each a multiple of 64
SHAPES = {"square": (1.0, 1.0), "wide": (1.3125, 0.75), "tall": (0.75, 1.3125)}


def shaped(width: int, height: int, side: int) -> tuple[int, int]:
    """A picture drawn from one `width` × `height` (29.6б): as many pixels as the model's side squared, in its shape;
    each side a multiple of 64 within SIDES."""
    root = math.sqrt(width / height)
    return (min(SIDES[1], max(SIDES[0], round(side * root / 64) * 64)),
            min(SIDES[1], max(SIDES[0], round(side / root / 64) * 64)))  # fmt: skip


# a video's (29.8; Wan2.2-TI2V-5B): 832×480 on most cards, its own 1280×704 with «Качественнее» (29.1: much better)
VIDEO = {"wide": (832, 480), "tall": (480, 832), "square": (640, 640)}
VIDEO_HD = {"wide": (1280, 704), "tall": (704, 1280), "square": (960, 960)}
FPS = 24
SECONDS = (0.5, 5.0)  # (50.4) a director's scene is 5 s at most: LTX's 121 frames
FILM_SECONDS = (5, 120)  # (64.12) a film of «Режиссёр»: any number of seconds between; 0 - the director says how many
STEPS = (1, 60)  # a video's own steps and guidance, said with a request (50.4)
GUIDANCE = (1.0, 15.0)
TRIAL = (480, 272)  # a video model's trial (29.8а): small and short
# a video family's own clip (48.3): its frames a second, its frames' step (Wan's VAE takes 4k+1, LTX's 8k+1), the grid
# its sides keep (LTX's 32), its sizes - TI2V-5B's unless its catalog entry (`clip`) says
CLIP = {"fps": FPS, "step": 4, "grid": 16, "sizes": VIDEO, "hd": VIDEO_HD}


def clip_of(clip: dict | None) -> dict:
    """A family's clip (48.3) over TI2V-5B's: what it does not say is TI2V-5B's; its sizes as (width, height)."""
    out = {**CLIP, **(clip or {})}
    for key in ("sizes", "hd"):
        out[key] = {shape: (int(side[0]), int(side[1])) for shape, side in out[key].items()}
    return out


def shape_of(width: int, height: int) -> str:
    """A video's shape by its first frame (48.5): the engine crops the picture to the video's - the nearest keeps
    most."""
    ratio = width / height
    return "wide" if ratio >= 1.15 else "tall" if ratio <= 1 / 1.15 else "square"


def video_size(shape: str, hd: bool, clip: dict | None = None) -> tuple[int, int]:
    sizes = (clip or CLIP)["hd" if hd else "sizes"]
    return tuple(sizes.get(shape, sizes["wide"]))


def frames_for(seconds: float, fps: int = FPS, step: int = 4) -> int:
    """A video's frames for so many seconds: step·k+1, as the family's VAE takes them (Wan's 4k+1, LTX's 8k+1)."""
    return max(1, round(seconds * fps / step)) * step + 1


def scene_modes(modes: list[str], photo: bool) -> list[str]:
    """How a film's scenes may begin («Режиссёр», stage 50), the best first: by what its video model films (`modes`:
    text, picture, frames) and whether the film has the product's photo. picture - from the photo; continue - from
    the last frame of the scene before (the model must film by a picture); frames - from that frame to the photo;
    text - by words alone."""
    out = ["picture"] if photo and "picture" in modes else []
    out += ["continue"] if "picture" in modes else []
    out += ["frames"] if photo and "frames" in modes else []
    return out + (["text"] if "text" in modes else [])


def can_film(modes: list[str], photo: bool) -> bool:
    """Whether a video model films a film at all: its first scene begins by the product's photo or by words - it has no
    scene before it to go on from, as `scene_modes` of a model that films only by a picture still offers (64.1)."""
    return any(mode in ("picture", "text") for mode in scene_modes(modes, photo))


def film_model(models: list[dict], photo: bool, named: str = "", kept: str = "") -> dict | None:
    """The video model that films a film (64.1), of those on this computer - the hub films by it, the window names it:
    `named` - the person's choice, and no other: None - it is here no more; else `kept` - the one «Авто» took for this
    film - while it is here and films such a film; else the first that films as the film needs, by its photo or by
    words (`modes`; a model that does not say - by words, as the Studio takes it)."""
    if named:
        return next((m for m in models if m["model_id"] == named), None)
    films = {m["model_id"]: m.get("modes") or ["text"] for m in models}
    if kept in films and can_film(films[kept], photo):
        return next(m for m in models if m["model_id"] == kept)
    need = "picture" if photo else "text"
    return next((m for m in models if need in films[m["model_id"]]), models[0] if models else None)


def trial_size(clip: dict | None = None) -> tuple[int, int]:
    """A video model's trial size (29.8а): small, each side up to the family's grid (48.3)."""
    grid = (clip or CLIP)["grid"]
    return tuple(math.ceil(side / grid) * grid for side in TRIAL)


def size_for(shape: str, side: int) -> tuple[int, int]:
    """The picture's width and height: the model's side in this shape, each a multiple of 64."""
    w, h = SHAPES.get(shape, SHAPES["square"])
    return max(64, round(side * w / 64) * 64), max(64, round(side * h / 64) * 64)


def snap(side: float) -> int:
    return min(SIDES[1], max(SIDES[0], round(side / GRID) * GRID))


def half(width: int, height: int) -> tuple[int, int] | None:
    """A quarter of the pixels; None when a side would fall under SIDES[0]."""
    if min(width, height) / 2 < SIDES[0]:
        return None
    return snap(width / 2), snap(height / 2)


def moved(width: int, height: int, size: int, to: int) -> tuple[int, int]:
    """The size in a model of side `to` that a model of side `size` had as width × height."""
    if size == to:
        return width, height
    return snap(width * to / size), snap(height * to / size)


def fit(width: int, height: int, pixels: int) -> tuple[int, int]:
    """No more than `pixels`: the size that came out here."""
    if not pixels or width * height <= pixels:
        return width, height
    scale = math.sqrt(pixels / (width * height))
    return snap(width * scale), snap(height * scale)
