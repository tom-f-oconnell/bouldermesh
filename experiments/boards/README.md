# Boards: the pilot

Training boards (the Tension Board, the MoonBoard, the Kilter Board) are the same in every gym: one flat surface, the
same holds at the same places. So a photo or a video frame of any copy of a board, once lined up with the board's
layout, is a picture of every hold in it, each known by name and seen from a known direction. This folder is the first
test of that, on the Tension Board 2: how many frames of web video line up, how well, and from which directions and
how closely each hold shape ends up seen. What it found is in [design.md](../../design.md#boards-the-pilot).

## What's here

| File | What it does |
|---|---|
| `layout.py` | A board's holds from Tension's own hold tables: place, shape, turn, material, and which sizes have each |
| `lineup.py` | Lines a picture up with a layout, from its wooden holds (or, on bare plywood, its plastic ones); the camera's place from that; tells a board from the app's picture of one |
| `photos.py` | Every picture of a folder against both layouts, with the board's size told from which parts are there |
| `video.py` | A video's frames, each followed from the one before where the camera didn't move |
| `coverage.py` | From which of 25 directions, and how closely, each shape was seen |
| `chains.py` | Lined-up frames followed on in time, six frames a second, into where the camera came closer |
| `fullsize.py` | The same moments of a video at 1080p and at its full size: a pixel's size, and how sharp holds' edges are |
| `pilot.py` | All of it over a folder of videos, with a report |

## The makers' data stays out of the repository

The layout is Tension's: their public pages "Hold Details Table - Mirror Layout" and "- Spray Layout" carry it as JSON
(a hold a row: its ID, column, row, direction, material, and the smallest board it's on). It's kept in a folder
outside this repository and passed by path. Nothing here copies it, their drawings or their app's data in.

    mkdir -p /data/tom/boards && cd /data/tom/boards
    curl -sL -A "Mozilla/5.0" https://tensionclimbing.com/pages/hold-details-table-mirror-layout -o mirror.html
    curl -sL -A "Mozilla/5.0" https://tensionclimbing.com/pages/hold-details-table-spray-layout -o spray.html
    python3 - <<'PY'
    import json
    for name in ("mirror", "spray"):
        page = open(f"{name}.html", encoding="utf-8", errors="replace").read()
        rows, _ = json.JSONDecoder().raw_decode(page, page.index("const tableData = ") + len("const tableData = "))
        json.dump(rows, open(f"{name}-table.json", "w"))
    PY

## Running

It needs the repository's own Python (OpenCV, NumPy, SciPy) and ffmpeg. Videos come through the site's volunteers,
never from YouTube on this machine: `deploy/ask.py` (the README's "YouTube for an experiment on another machine").

    venv/bin/python experiments/boards/layout.py /data/tom/boards/mirror-table.json 12x12
    venv/bin/python experiments/boards/lineup.py /data/tom/boards/mirror-table.json photo.jpg overlay.jpg
    python3 deploy/ask.py new "Pilot" --soon --video <ids>         # then: deploy/ask.py get <ask> /data/tom/boards/asks
    venv/bin/python experiments/boards/pilot.py /data/tom/boards/mirror-table.json /data/tom/boards/spray-table.json \
        /data/tom/boards/asks/videos /data/tom/boards/pilot --jobs 8

    venv/bin/python experiments/boards/chains.py <mirror> <spray> <video> /data/tom/boards/pilot/<id>   # then pilot.py again
    python3 deploy/ask.py new "Full size" --soon --full <id>       # up to 2160p and 4 GB; get puts it in <folder>/full
    venv/bin/python experiments/boards/fullsize.py <mirror> <spray> <1080p video> /data/tom/boards/pilot/<id> <full-size video> <out>

A 30 minute video is about 900 frames and takes a few minutes on 8 cores; following its frames in, a minute more.
