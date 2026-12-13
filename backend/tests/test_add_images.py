import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

from scripts.add_images import DEFAULT_PACK, card_id_for, dump_pack, process
from scripts.seed import PackIn


@pytest.fixture
def pack(tmp_path: Path) -> Path:
    copy = tmp_path / "pack.json"
    shutil.copy(DEFAULT_PACK, copy)
    return copy


def make_image(
    path: Path, size: tuple[int, int], color: str = "red", mode: str = "RGB"
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, color).save(path)


def test_card_id_normalisation() -> None:
    assert card_id_for(Path("Satoru_Gojo.PNG")) == "satoru-gojo"
    assert card_id_for(Path(" ryomen sukuna .jpg")) == "ryomen-sukuna"


def test_dump_pack_round_trips_the_real_file_exactly() -> None:
    """The writer must reproduce the repo's formatting byte for byte."""
    original = DEFAULT_PACK.read_text()
    assert dump_pack(json.loads(original)) == original


def test_images_are_cropped_converted_and_wired_in(tmp_path: Path, pack: Path) -> None:
    src, out = tmp_path / "raw", tmp_path / "cards"
    make_image(src / "Satoru_Gojo.png", (1200, 900))  # landscape: must be cropped
    make_image(src / "ryomen-sukuna.jpg", (300, 300), "blue")  # small: upscaled
    make_image(src / "mai-zenin.png", (800, 1000), mode="RGBA", color="green")

    summary = process(src, pack, out)

    assert len(summary["added"]) == 3 and summary["unknown"] == []
    cards = {c["id"]: c for c in json.loads(pack.read_text())["cards"]}
    for cid in ("satoru-gojo", "ryomen-sukuna", "mai-zenin"):
        url = cards[cid]["image_url"]
        assert url.startswith(f"/cards/{cid}-") and url.endswith(".webp")
        with Image.open(out / url.removeprefix("/cards/")) as img:
            assert img.format == "WEBP" and img.size == (400, 560)
    PackIn.model_validate_json(pack.read_text())  # the seed still accepts it
    assert len(summary["missing"]) == 42 - 3


def test_unknown_names_and_duplicates_are_skipped(tmp_path: Path, pack: Path) -> None:
    src = tmp_path / "raw"
    make_image(src / "gojo.png", (400, 560))  # not a card id
    make_image(src / "satoru-gojo.png", (400, 560))
    make_image(src / "Satoru_Gojo.jpg", (400, 560))  # same card id again
    (src / "notes.txt").write_text("not an image")  # ignored: wrong extension

    summary = process(src, pack, tmp_path / "cards")

    assert summary["unknown"] == ["gojo.png"]
    assert len(summary["duplicates"]) == 1
    assert len(summary["added"]) == 1


def test_rerun_is_a_no_op_and_a_new_image_replaces_the_old_file(
    tmp_path: Path, pack: Path
) -> None:
    src, out = tmp_path / "raw", tmp_path / "cards"
    make_image(src / "satoru-gojo.png", (400, 560), "red")
    process(src, pack, out)
    first = json.loads(pack.read_text())
    first_url = next(c for c in first["cards"] if c["id"] == "satoru-gojo")["image_url"]

    again = process(src, pack, out)
    assert again["added"] == [] and again["unchanged"] == ["satoru-gojo"]

    make_image(src / "satoru-gojo.png", (400, 560), "blue")  # new art, same name
    process(src, pack, out)
    second = json.loads(pack.read_text())
    second_url = next(c for c in second["cards"] if c["id"] == "satoru-gojo")[
        "image_url"
    ]

    assert second_url != first_url  # new content -> new URL -> no stale cache
    assert not (out / first_url.removeprefix("/cards/")).exists()  # old file cleaned up
    assert [p.name for p in out.iterdir()] == [second_url.removeprefix("/cards/")]


def test_dry_run_writes_nothing(tmp_path: Path, pack: Path) -> None:
    src, out = tmp_path / "raw", tmp_path / "cards"
    make_image(src / "satoru-gojo.png", (400, 560))
    before = pack.read_text()
    summary = process(src, pack, out, dry_run=True)
    assert len(summary["added"]) == 1
    assert pack.read_text() == before and not out.exists()
