# BoulderMesh: notes for Claude

- `MESH_RULES` in backend/server.py marks every mesh made under an older value as old: tagged so to editors, hidden
  from visitors' lists of a boulder's meshes, and counted as to be made again. Ask the user before raising it.
- Before implementing a change that might call for raising it, say so and confirm with the user first. That's any
  change to what an area meshes, or from which photos: what counts as one boulder or a group, pooling, what a boulder's
  mesh leaves out, the off-topic filter's verdicts, harvest sources, or COLMAP/OpenMVS settings that change which
  photos are placed.
- Remake only the meshes a change would actually change (the user, Nov 24): for each change to how meshes are made,
  first look for a check quicker than remaking of which meshes it touches (as `backend/roicrop.py` does for OpenMVS's
  cropping), and give those a tier of their own; raise `MESH_RULES` or `PIPELINE_VERSION` only where no such check can
  be had.
- When pointing the user at meshes or climbs to look at, give full links (https://boulderme.sh/m/<mesh id>,
  https://boulderme.sh/c/<climb slug>), never bare IDs.
- When the user asks to deploy, run `WAIT_MINUTES=100000 ./deploy.sh --after` (in the background), as if they'd answered
  [a] at its question: no new work is taken, and it restarts once what's in progress has finished. The large
  WAIT_MINUTES matches [a] at a terminal, which waits as long as it takes; without it, a run with no terminal restarts
  anyway after 90 min.
- The admin page's Dev tab is for results the user has to judge by eye or study: mesh/texture quality comparisons,
  benchmarking results, other in-depth tests. Not screenshots of new UI features, unless one visual part is complicated
  and may not look as intended (the user, Dec 2). For those, put them on the admin
  page's Dev tab with `python3 deploy/show.py "Title" --note "what to look for" --row "label" a.png="Before"
  b.png="After"` and say its title, rather than giving paths in a scratch folder (the user mostly works over SSH, and asked
  for this Dec 1). It sends over SSH at once, with no deploy. The note says what each column is and which commit, in the
  user's local time. Only what's for them to look at, not every screenshot taken; never secrets or others' private data.
  Delete nothing there: the user does.
- A mesh made offline in an experiment, to show in the viewer or keep: `python3 deploy/intake.py send <project id>
  <mesh folder> "Title" --note "how it was made"`, then `status <id>` (over SSH, no token). It becomes the project's
  mesh as one made there would (or an older version, if it places fewer photos), so it's a change to the live site: only
  when the user asked for that mesh to go there.
- YouTube videos, their details or searches for an experiment: ask the server's volunteers with `python3 deploy/ask.py
  new "Title" --video <id> --search "words"`, then `status` and `get <id> <folder>` (it goes over SSH, needs no token,
  and `close <id>` when done). Never fetch from YouTube on hal or the server itself. A volunteer brings 15 videos an hour
  at most, after harvests': ask for what the experiment needs, and warn the user first if that's more than a few dozen.
  `--soon` (25 videos at most) puts an ask ahead of harvests' videos: only for something the user is waiting on.
  `--full <id>` brings a video at up to 2160p and 4 GB (6 an ask): gigabytes of a volunteer's sending each, kept in
  the server's `data/cache/videos-full` until deleted by hand, so say what you asked for and how big it came. It's
  fetched only where YouTube has it bigger than the cache's copy; `--sizes <id>` asks which sizes videos have (their
  bytes too) without fetching any, so ask that first and add up the gigabytes before a `--full` of more than a few.
- Changing code that beta finding (`beta.analyse_video()`) or bodies (`body.make()`) reach, in a way that can't change
  what they make (a refactor, a log line, a speed-up): add the fingerprint from before the change to
  `codestamp.SAME` in the same commit (`./venv/bin/python -c "import sys; sys.path.insert(0, 'backend'); import
  codestamp; print(codestamp.of('found'), codestamp.of('body'), codestamp.also('seen'))"` before editing), so the owner
  isn't shown them as old. The third is of the looking at a body's frames (`body.looking()`: `observe()`, `Sam`, and
  `Rock`, which the solve uses too), and goes in `SAME["seen"]` the same way: bodies are made again without their videos
  or SAM only from what was kept by looking code that counts as now's. They're reached by name through helpers in other
  modules too (meshclean.py, geometry and video reading), so run `./venv/bin/python tests/test_codestamp.py` before
  committing any change under `backend/`: it fails when one of the three has moved from what it holds (`PINNED`), and
  says what to do. 9dc4160 moved all three with an argument added to `meshclean._read_glb()`, and its deploy set every
  video's beta to be found again (Dec 8, 2026).
