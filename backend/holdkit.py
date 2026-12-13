"""A climb's holds made as solids (holdsolid.py), as a kit to download or send to be made: each hold's STL, how to print
or machine them so they'll take a climber, what each is fixed with, and where each goes on its wall.

    write()         a folder of it: <n>-<role>.stl for each hold, README.txt, layout.svg, holds.json, for a print
                    print-settings.ini (PrusaSlicer's, to load), and all of it as one .zip
    craftcloud()    the holds' files put in a basket at Craftcloud (a printing marketplace), by their links: its page
    slicer_links()  a file's link as the slicers that open one take it (OrcaSlicer, Cura, Bambu Studio)

What the settings are from is in design.md ("Holds to print or machine").
"""
from __future__ import annotations

import json
import re
import urllib.request
import zipfile
from pathlib import Path

import holdsolid

VERSION = 1
PETG_G_CM3, WOOD_G_CM3 = 1.27, 0.68     # a solid print's plastic; birch plywood
BIG_MM = 130.0          # a hold wider than this may be printed with thick walls and less than solid inside (EN 12572-3's "L" and up)
TORQUE = "20 Nm (15 ft-lb)"
CRAFTCLOUD_API = "https://customer-api.craftcloud3d.com/configuration"
CRAFTCLOUD_PAGE = "https://craftcloud3d.com/configuration/{id}"
SERVICE_SAY = ("Choose PA12 nylon (MJF or SLS), which is as strong across its layers as along them; or PETG (ASA for "
               "outdoors) printed solid (100% infill). Not PLA or standard resin.")
# PrusaSlicer's print settings for a hold (its File > Import > Import Config): what PRINT says, for a 0.4 mm nozzle or wider
PRUSA_INI = """# BoulderMesh: print settings for climbing holds (PrusaSlicer: File > Import > Import Config).
# Filament: PETG (ASA outdoors). Lay the hold as its file has it: flat back on the bed.
layer_height = 0.3
first_layer_height = 0.3
perimeters = 4
top_solid_layers = 6
bottom_solid_layers = 6
fill_density = 100%
fill_pattern = rectilinear
support_material = 1
support_material_buildplate_only = 1
support_material_threshold = 40
fuzzy_skin = external
fuzzy_skin_thickness = 0.3
fuzzy_skin_point_dist = 0.8
brim_width = 3
"""


def slug(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40] or "climb"


def file_of(hold: dict) -> str:
    return f"{hold['n']:02d}-{hold['role']}.stl"


def slicer_links(url: str) -> list[dict]:
    """A file's link (https, ending .stl) as each slicer that opens links from any site takes it: [{name, url}].
    PrusaSlicer isn't one: it opens links to Printables and Thingiverse only."""
    return [{"name": "OrcaSlicer", "url": f"orcaslicer://open?file={url}"}, {"name": "Cura", "url": f"cura://open?file={url}"},
            {"name": "Bambu Studio", "url": f"bambustudio://open?file={url}"}]


def craftcloud(urls: list[str], timeout: float = 30.0) -> str:
    """Files put in one basket at Craftcloud, which fetches each from its link: the basket's page, where materials,
    printers' prices and the order are chosen.

    Raises:
        ValueError: Craftcloud didn't take them.
    """
    if not urls:
        raise ValueError("no files")
    body = json.dumps({"items": [{"modelUrl": u} for u in urls]}).encode()
    req = urllib.request.Request(CRAFTCLOUD_API, data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=UTF-8", "User-Agent": "BoulderMesh"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            got = json.loads(resp.read())
    except (OSError, ValueError) as e:
        raise ValueError(f"Craftcloud didn't take them ({type(e).__name__}: {e})") from None
    cid = str(got.get("configurationId") or "")
    if not re.fullmatch(r"[0-9a-fA-F-]{8,64}", cid):
        raise ValueError("Craftcloud's answer had no basket in it")
    return CRAFTCLOUD_PAGE.format(id=cid)


# ------------------------------------------------------------------------------------------------- what to do with them
def _fixing_say(opts: dict) -> list[str]:
    b = holdsolid.BOLTS[opts["bolt"]]
    if opts["head"] == "countersunk":
        c = b["countersunk"]
        head = [f"  Bolt: {b['name']} {c['bolt']}, long enough to go 15-20 mm into the T-nut.",
                f"  Its seat is a cone {c['across']:g} mm across. A cone wedges what it sits in apart: fine in plywood, a risk in a print",
                "  or a board with the grain along the wall. Where in doubt, make it with a cap head's flat seat instead."]
    else:
        c = b["cap"]
        head = [f"  Bolt: {b['name']} {c['bolt']}, long enough to go 15-20 mm into the T-nut.",
                f"  Always with a steel washer under its head: {c['washer']}. The recess is {c['recess']:g} mm across for it.",
                "  Not a countersunk bolt: its cone would wedge the seat apart."]
    return ["FIXING",
            *head,
            f"  Tighten to about {TORQUE}: firm with a hand key, never an impact driver. Tighter cracks holds;",
            "  it's the commonest way they break. Tighten again after a day (it settles), then check now and then.",
            f"  The small holes are for {holdsolid.SCREW['name']}s, to stop the hold turning: every hold wants",
            f"  one. A hold a climber can pull on more than {holdsolid.SCREW_TWO_MM:.0f} mm from its bolt (a big one, or one whose bolt is off its",
            "  middle) has two, one each side of the bolt: use both.",
            "  A hold listed as \"screws\" was too thin for a bolt's head: it has two or three screw holes, all to be used,",
            "  into the wall's plywood (18 mm or thicker), with screws that go at least 15 mm into it."]


PRINT = """HOW TO PRINT THEM
  Plastic     PETG indoors, ASA outdoors or in sun. Not PLA: it's brittle, creeps under the bolt and softens in a
              hot room or car (the standard for holds, EN 12572-3, tests them from -30 to +70 C).
  Which way   As the file lies: flat back on the bed. The layers are then parallel to the wall, the bolt clamps them
              together, and a pull along the wall can't peel them apart. A hold printed on its side is about half
              as strong.
  Layers      0.3 mm with a 0.6 mm nozzle; or 0.2 mm with a 0.4 mm one (slower, no weaker).
  Inside      Solid: 100% infill (rectilinear). It's what the one published break test of printed holds used: PETG
              crimps broke at 11.6 kN on average, polyurethane ones of the same shape at 9.6 kN.
              For a hold over {big:.0f} mm across, to save plastic: 8 perimeters, 6 top and 6 bottom layers, 40% gyroid
              infill, and a modifier (a cylinder 30 mm across, over the bolt hole, the hold's whole height) set to
              100% infill, so the bolt's seat is solid. Check the preview round the hole.
  Supports    From the bed only, for lips that overhang (over about 40 degrees). The bolt's recess needs none.
  Surface     Fuzzy skin on the outside walls (0.3 mm thick, 0.8 mm point distance) gives it grip; or sand it and
              paint it with a texture paint. Leave the back and the bolt's seat smooth.
  print-settings.ini has these for PrusaSlicer (File > Import > Import Config); the same names are in OrcaSlicer,
  Bambu Studio and Cura.
  From a printing service: PA12 nylon (MJF or SLS), which is as strong across its layers as along them; or PETG
  (ASA outdoors) printed solid. Not PLA or standard resin.

HOW STRONG
  A 250 lb (113 kg) climber weighs 1.1 kN. The hardest pull measured on one hold in a dynamic move is about 1.6
  times body weight (1.8 kN), and EN 12572-3 asks a hold to take 2.4 kN for a minute. A solid PETG hold printed flat
  has several times that in the one test there is. But these shapes are from scans and none has been load tested:
  the numbers are a reason to expect them to hold, not a rating.
  So before trusting one: bolt it up within reach of the ground, hang your whole weight on it and bounce, pulling
  every way it will be pulled. Look round the bolt and along the layers for cracks or whitening, then and from
  time to time. Don't set a printed hold where its breaking would mean a bad fall.
"""

WOOD = """HOW TO MACHINE THEM
  Wood        Birch plywood, its plies parallel to the wall (what Moon's wooden holds are): it can't split along a
              grain. Or a clear hardwood board: poplar (tulipwood) for big holds, cherry, maple, beech or ash for
              small, its grain along the hold's longest way and across the pull. Not oak, which splits at the bolt.
  Thickness   Each hold's is listed below; plane or glue up stock to it. (Moon's are 23, 35 and 50 mm.)
  Cutting     Three axes, the hold's back down on the bed. There is nothing in these models a cutter coming straight
              down can't reach: no undercut, and no hollow tighter than a {tool:g} mm ball-nose cutter.
              Rough it out, then finish with that cutter stepping over 8-12% of its width (0.5-0.75 mm).
              A hold thicker than about four times the cutter's width wants a longer cutter for its sides.
              Cut round the rim last, on tabs. Drill the bolt and screw holes through from the front.
  Finish      Sand by hand, 120 then 240 grit, breaking any edge the cutter left sharp. Leave it bare: varnish and
              oil are slippery, and bare wood takes chalk.
  Every edge in these models is rounded to {edge:g} mm or more, and roughness finer than about {smooth:g} mm is smoothed
  away: they're made to feel like board holds, not like the rock.

HOW STRONG
  A 250 lb (113 kg) climber weighs 1.1 kN; the hardest pull measured on one hold in a dynamic move is about 1.6 times
  body weight. Sound wood this thick takes that easily; what breaks wooden holds is splitting at the bolt (wrong
  grain, a countersunk bolt in solid wood, over-tightening) and thin lips across the grain.
  None of these shapes has been load tested. Before trusting one: bolt it up within reach of the ground, hang your
  whole weight on it and bounce, pulling every way it will be pulled, and look for cracks.
"""

GRADE = {"fine": "fine", "soft": "soft: no small edges", "coarse": "COARSE: a bulge only", "none": "nothing there"}


def _lean(deg: float) -> str:
    return "vertical" if abs(deg) < 1 else f"{abs(deg):.0f} degrees {'overhanging' if deg > 0 else 'slab'}"


def readme(about: dict, made: dict, opts: dict) -> str:
    """The kit's README: what's in it, how to make and fix the holds, each hold's size and warnings, where each goes."""
    how = opts["how"]
    holds = made["holds"]
    ok = [h for h in holds if "error" not in h]
    L = [f"Holds of {about.get('name') or 'a climb'}, to {'3D print' if how == 'print' else 'machine in wood'}",
         f"Made by BoulderMesh{' from ' + about['link'] if about.get('link') else ''}",
         "",
         "Each .stl is one hold, in millimetres, lying on its flat back: x to the right, y up the wall, z out of it.",
         "layout.svg shows where each goes on its wall. holds.json has all of this as data.",
         ""]
    if about.get("scale_pct"):
        L += [f"The rock's size is known to about {about['scale_pct']:.0f}% either way, so these holds' size and spacing are too.", ""]
    rough = [h for h in ok if h["look"]["grade"] == "coarse"]
    if rough:
        L += [f"{len(rough)} of {len(ok)} are from a mesh too coarse there to show the hold itself: they come out as the rock's bulges and",
              "hollows, not its edges. They're marked COARSE below. A close-up capture of the holds with the phone app makes the",
              "mesh fine enough.", ""]
    L += [(PRINT.format(big=BIG_MM) if how == "print" else
           WOOD.format(tool=opts["tool_mm"] or 6.35, edge=opts["edge_mm"], smooth=max(opts["smooth_mm"], 1.0))).rstrip(), ""]
    L += _fixing_say(opts) + [""]
    L += ["THE HOLDS", "  (size: across x up x out of the wall, mm; the last is the stock's thickness for wood)", ""]
    density = PETG_G_CM3 if how == "print" else WOOD_G_CM3
    for h in holds:
        L.append(f"  {h['n']:02d} {h['role']}" + (f"   {file_of(h)}" if "error" not in h else "   NOT MADE"))
        if "error" in h:
            L += [f"       {h['error']}", ""]
            continue
        fix = h["fix"]
        fixed = (f"bolt {fix['bolt']['at'][0]:+.0f}, {fix['bolt']['at'][1]:+.0f} mm from its middle" + (f", and {len(fix['screws'])} screw{'s' if len(fix['screws']) > 1 else ''}" if fix["screws"] else "")
                 if fix["kind"] == "bolt" else f"screws: {len(fix['screws'])}")
        L.append(f"       {h['mm'][0]:.0f} x {h['mm'][1]:.0f} x {h['mm'][2]:.0f} mm, {h['volume_cm3']:.0f} cm3, about {h['volume_cm3'] * density:.0f} g"
                 f"{' solid' if how == 'print' else ''}; {fixed}")
        L.append(f"       the mesh there: {GRADE[h['look']['grade']]}" + (f" (triangles {h['look']['edge_mm']:.0f} mm)" if h["look"].get("edge_mm") else ""))
        for note in [*h["look"]["notes"], *h.get("notes", []), *([f"its back wants a wall {_lean(h['overhang_deg'])}: the rock round it is {h['tilt']['wanted_deg']:.0f} degrees off its wall, more than a hold can be cut to"] if h["tilt"]["limited"] else [])]:
            L.append(f"       ! {note}")
        L.append("")
    L += ["WHERE THEY GO"]
    walls = made["walls"]
    if opts.get("wall_deg") is not None:
        L.append(f"  Cut for a wall {_lean(opts['wall_deg'])}: on it each hold is to gravity as on the rock.")
    elif len(walls) == 1:
        L.append(f"  One flat wall, {_lean(walls[0]['overhang_deg'])}: the plane that fits the rock round the climb's holds.")
    else:
        L.append(f"  The rock isn't flat enough for one wall: {len(walls)} walls, each the plane that fits the rock round its holds.")
    L.append("  The arrow on a printed hold's back points up the wall. Positions are of holds' middles, in mm right and up from")
    L.append("  the wall's lowest and leftmost hold; move each to the nearest T-nut, keeping the pattern.")
    for j, w in enumerate(walls):
        mine = [h for h in holds if h["wall"] == j]
        if not mine:
            continue
        L += ["", f"  Wall {j + 1}: {_lean(w['overhang_deg'])}" + (f" (the rock there: {_lean(w['rock_deg'])})" if abs(w["rock_deg"] - w["overhang_deg"]) >= 1 else "")]
        for h in mine:
            L.append(f"    {h['n']:02d} {h['role']:<7}{h['at_mm'][0]:>6.0f} right {h['at_mm'][1]:>6.0f} up" + ("   (not made)" if "error" in h else ""))
    L += ["", "The shapes are from photos and videos of the rock: see the mesh's page for whose, and their licences.", ""]
    return "\n".join(L)


def layout_svg(made: dict) -> str:
    """Where the holds go, as a drawing: each wall's holds as circles their own size with their numbers, a 100 mm grid,
    side by side."""
    S, PAD, GAP = 0.25, 30, 60     # pixels a millimetre
    parts, x0, height = [], PAD, 0.0
    for j, w in enumerate(made["walls"]):
        mine = [h for h in made["holds"] if h["wall"] == j]
        if not mine:
            continue
        r = max(h["radius_mm"] for h in mine)
        wide = max(h["at_mm"][0] for h in mine) + 2 * r
        tall = max(h["at_mm"][1] for h in mine) + 2 * r
        height = max(height, tall)
        g = [f'<g transform="translate({x0:.0f},{PAD + 20})">', f'<text x="0" y="-8" class="t">Wall {j + 1}: {_lean(w["overhang_deg"])}</text>',
             f'<rect x="0" y="0" width="{wide * S:.1f}" height="{tall * S:.1f}" class="w"/>']
        for k in range(0, int(wide) + 1, 100):
            g.append(f'<line x1="{k * S:.1f}" y1="0" x2="{k * S:.1f}" y2="{tall * S:.1f}" class="g"/>')
        for k in range(0, int(tall) + 1, 100):
            g.append(f'<line x1="0" y1="{(tall - k) * S:.1f}" x2="{wide * S:.1f}" y2="{(tall - k) * S:.1f}" class="g"/>')
        for h in mine:
            cx, cy = (h["at_mm"][0] + r) * S, (tall - h["at_mm"][1] - r) * S
            g.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{h["radius_mm"] * S:.1f}" class="{"h x" if "error" in h else "h"}"/>')
            if h.get("fix", {}).get("bolt"):
                bx, by = h["fix"]["bolt"]["at"]
                g.append(f'<circle cx="{cx + bx * S:.1f}" cy="{cy - by * S:.1f}" r="1.6" class="b"/>')
            g.append(f'<text x="{cx:.1f}" y="{cy + 4:.1f}" class="n">{h["n"]}</text>')
        g.append("</g>")
        parts.append("\n".join(g))
        x0 += wide * S + GAP
    W, H = x0 - GAP + PAD, height * S + 2 * PAD + 20
    style = (".t{font:12px sans-serif}.n{font:11px sans-serif;text-anchor:middle}.w{fill:#f6f6f6;stroke:#888}.g{stroke:#ddd;stroke-width:.5}"
             ".h{fill:#cfd8e6;stroke:#335;stroke-width:1}.h.x{fill:none;stroke-dasharray:3 3}.b{fill:#335}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}"><style>{style}</style>'
            f'<text x="{PAD}" y="16" class="t">Where the holds go: the grid is 100 mm, a dot is a bolt, up is up the wall</text>\n' + "\n".join(parts) + "</svg>\n")


def plain(made: dict) -> dict:
    """What was made without its solids, as JSON keeps it: each hold with its file's name."""
    holds = []
    for h in made["holds"]:
        one = {k: v for k, v in h.items() if k not in ("V", "F", "frame")}
        if "F" in h:
            one.update(file=file_of(h), faces=int(len(h["F"])))
        holds.append(one)
    return {"walls": made["walls"], "holds": holds}


def write(out: Path, made: dict, opts: dict, about: dict) -> dict:
    """A kit's folder from holdsolid.make()'s holds.

    Args:
        about: {"name": the climb's, "link": its mesh's page, "scale_pct": how well the rock's size is known, either way}.

    Returns:
        {"zip": its name, "bytes", "walls", "holds": plain()'s, each made one with "bytes"}.
    """
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    kept = plain(made)
    names = []
    for h, k in zip(made["holds"], kept["holds"]):
        if "F" not in h:
            continue
        holdsolid.write_stl(out / k["file"], h["V"], h["F"], f"{about.get('name') or ''} {h['n']}")
        k["bytes"] = (out / k["file"]).stat().st_size
        names.append(k["file"])
    (out / "README.txt").write_text(readme(about, made, opts))
    (out / "layout.svg").write_text(layout_svg(made))
    (out / "holds.json").write_text(json.dumps({"v": VERSION, "solid_v": holdsolid.VERSION, "about": about, "options": opts, **kept}, indent=1))
    names += ["README.txt", "layout.svg", "holds.json"]
    if opts["how"] == "print":
        (out / "print-settings.ini").write_text(PRUSA_INI)
        names.append("print-settings.ini")
    zname = f"{slug(about.get('name'))}-holds-{opts['how']}.zip"
    with zipfile.ZipFile(out / (zname + ".part"), "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name in names:
            z.write(out / name, name)
    (out / (zname + ".part")).replace(out / zname)
    return {"zip": zname, "bytes": (out / zname).stat().st_size, **kept}
