"""Generate a clearly synthetic diagnostic preview, never a user-photo final."""

import argparse
import json
from pathlib import Path

from PIL import Image

from test_collage import collage, fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True)
    args = parser.parse_args()
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=False)
    plan = fixture(work)
    placements = [
        (270, [170, 240], -4), (250, [462, 280], 2), (230, [744, 220], -1),
        (245, [160, 650], 3), (280, [466, 660], -2), (240, [754, 625], 3),
        (240, [170, 1060], -3), (255, [455, 1110], 2), (245, [747, 1080], -2),
    ]
    for index, (photo, placement) in enumerate(zip(plan["photos"], placements)):
        photo["width"], photo["center"], photo["angle"] = placement
        photo["border"] = ["thin", "instant", "none"][index % 3]
        if index in (1, 3, 7):
            with Image.open(photo["source"]) as image:
                image.transpose(Image.Transpose.ROTATE_90).save(photo["source"])
    plan["marks"] = [
        {"points": [[40, 470], [125, 488]], "color": "#84918e", "width": 2},
        {"points": [[40, 480], [125, 498]], "color": "#84918e", "width": 1},
    ]
    path = work / "synthetic-plan.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(plan, stream)
    result = collage.preview(path, work / "diagnostic")
    result["synthetic_only"] = True
    print(json.dumps(result))


if __name__ == "__main__":
    main()
