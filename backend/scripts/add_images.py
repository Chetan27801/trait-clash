"""Turn raw card art into game-ready images and wire them into the card pack.

Usage (from backend/):
    uv run python -m scripts.add_images ~/Downloads/jjk-art
    uv run python -m scripts.add_images ~/Downloads/jjk-art --dry-run

Input: a folder of PNG / JPG / WebP files named by card id, e.g. `satoru-gojo.png`
(case, spaces and underscores are forgiven: `Satoru_Gojo.PNG` works too).

For each image it:
  1. fixes phone-camera rotation (EXIF), crops to 3:4 keeping the upper part (faces),
     and resizes to 400x560
  2. saves WebP (<= ~60 KB) to frontend/public/cards/<id>-<hash>.webp, where <hash>
     is a short content hash: a changed image gets a new URL, so browsers never
     show a stale cached copy, and the files can be cached for a long time
  3. removes the card's previous image file, if it had one
  4. sets "image_url": "/cards/<id>-<hash>.webp" on that card in the pack JSON,
     keeping the file's formatting

Then, as DEPLOY.md Phase 7 says: re-seed Neon, then commit and push.
"""

import argparse
import hashlib
import io
import json
import re
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from scripts.seed import PackIn

BACKEND = Path(__file__).resolve().parent.parent
DEFAULT_PACK = BACKEND / "seed" / "jjk_v1.json"
DEFAULT_OUT = BACKEND.parent / "frontend" / "public" / "cards"
URL_PREFIX = "/cards/"

SIZE = (400, 560)  # 3:4 portrait, matches the card art box
FOCUS = (0.5, 0.2)  # crop around the upper fifth: where faces usually are
MAX_BYTES = 60_000
QUALITIES = (82, 75, 68, 60)  # try in order until the file is small enough
INPUT_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def card_id_for(path: Path) -> str:
    """`Satoru_Gojo.PNG` -> `satoru-gojo`."""
    return re.sub(r"[\s_]+", "-", path.stem.strip().lower())


def render_webp(src: Path) -> bytes:
    """Crop + resize + encode. Returns the WebP bytes."""
    with Image.open(src) as raw:
        img = ImageOps.exif_transpose(raw)
        img = img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB")
        img = ImageOps.fit(img, SIZE, method=Image.Resampling.LANCZOS, centering=FOCUS)
    data = b""
    for quality in QUALITIES:
        buf = io.BytesIO()
        img.save(buf, "WEBP", quality=quality, method=6)
        data = buf.getvalue()
        if len(data) <= MAX_BYTES:
            break
    return data


def file_name(card_id: str, data: bytes) -> str:
    return f"{card_id}-{hashlib.sha256(data).hexdigest()[:8]}.webp"


def process(
    src_dir: Path, pack_path: Path, out_dir: Path, dry_run: bool = False
) -> dict[str, Any]:
    """Do the work; returns a summary (also used by the tests)."""
    pack = json.loads(pack_path.read_text())
    cards = {c["id"]: c for c in pack["cards"]}
    sources = sorted(p for p in src_dir.iterdir() if p.suffix.lower() in INPUT_SUFFIXES)

    added: list[str] = []
    unchanged: list[str] = []
    unknown: list[str] = []
    duplicates: list[str] = []
    seen: set[str] = set()

    for src in sources:
        cid = card_id_for(src)
        if cid not in cards:
            unknown.append(src.name)
            continue
        if cid in seen:
            duplicates.append(src.name)
            continue
        seen.add(cid)

        data = render_webp(src)
        name = file_name(cid, data)
        url = URL_PREFIX + name
        card = cards[cid]
        if card.get("image_url") == url and (out_dir / name).exists():
            unchanged.append(cid)
            continue

        if not dry_run:
            out_dir.mkdir(parents=True, exist_ok=True)
            old = card.get("image_url")
            if old and old.startswith(URL_PREFIX) and old != url:
                (out_dir / old.removeprefix(URL_PREFIX)).unlink(missing_ok=True)
            (out_dir / name).write_bytes(data)
            card["image_url"] = url
        added.append(f"{cid} -> {url} ({len(data) // 1024} KB)")

    if added and not dry_run:
        PackIn.model_validate(pack)  # never write a pack the seed would reject
        pack_path.write_text(dump_pack(pack))

    missing = sorted(cid for cid, c in cards.items() if not c.get("image_url"))
    return {
        "added": added,
        "unchanged": unchanged,
        "unknown": unknown,
        "duplicates": duplicates,
        "missing": missing,
    }


def dump_pack(pack: dict[str, Any]) -> str:
    """Write the pack in the repo's existing style (tabs, one-line trait defs)."""
    traits = ",\n".join(
        "\t\t{ "
        + ", ".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in t.items())
        + " }"
        for t in pack["traits"]
    )
    head = [
        f"\t{json.dumps(k)}: {json.dumps(pack[k])}," for k in ("id", "name", "version")
    ]
    return (
        "{\n"
        + "\n".join(head)
        + f'\n\t"traits": [\n{traits}\n\t],\n\t"cards": [\n'
        + ",\n".join(_card_block(c) for c in pack["cards"])
        + "\n\t]\n}\n"
    )


def _card_block(card: dict[str, Any]) -> str:
    lines = ["\t\t{"]
    for key in ("id", "name", "rarity", "image_url"):
        if card.get(key) is not None:
            lines.append(f"\t\t\t{json.dumps(key)}: {json.dumps(card[key])},")
    lines.append('\t\t\t"traits": {')
    items = list(card["traits"].items())
    for i, (k, v) in enumerate(items):
        lines.append(
            f"\t\t\t\t{json.dumps(k)}: {v}" + ("," if i < len(items) - 1 else "")
        )
    lines += ["\t\t\t}", "\t\t}"]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "source", type=Path, help="folder with raw images named by card id"
    )
    parser.add_argument("--pack", type=Path, default=DEFAULT_PACK)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--dry-run", action="store_true", help="show what would change, write nothing"
    )
    args = parser.parse_args()

    if not args.source.is_dir():
        sys.exit(f"not a folder: {args.source}")
    summary = process(args.source, args.pack, args.out, dry_run=args.dry_run)

    prefix = "[dry run] " if args.dry_run else ""
    for line in summary["added"]:
        print(f"{prefix}added    {line}")
    for cid in summary["unchanged"]:
        print(f"{prefix}same     {cid}")
    for name in summary["unknown"]:
        print(f"{prefix}SKIPPED  {name}: no card with that id (check the spelling)")
    for name in summary["duplicates"]:
        print(f"{prefix}SKIPPED  {name}: another file already used that card id")
    print(
        f"\n{len(summary['added'])} added, {len(summary['unchanged'])} unchanged, "
        f"{len(summary['unknown']) + len(summary['duplicates'])} skipped; "
        f"{len(summary['missing'])} cards still without an image"
    )
    if summary["added"] and not args.dry_run:
        print("\nNext: re-seed Neon, then commit + push (DEPLOY.md, Phase 7).")


if __name__ == "__main__":
    main()
