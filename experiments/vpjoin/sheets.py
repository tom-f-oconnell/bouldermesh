"""A new mesh of a boulder against older ones, each drawn from the same photos' cameras as its own cameras.json has
them (so no frame need be shared), beside the photo. Run on the host with the repo's venv.

    sheets.py <out folder> <photos> <label=mesh folder> [<label=mesh folder> ...] -- <photo name> [...]

Each mesh is drawn shaded, then each textured. A photo a mesh doesn't place is left blank there. Sheets are written as
<out folder>/sheet-<photo>.jpg, and each mesh's count of faces and of the photos it places is printed."""
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).parent)); sys.path.insert(0, str(Path(__file__).parents[1] / "lostsurface"))
import look, lost


def camera(c):
    """A cameras.json entry as look.draw() takes it (the lens's distortion left out)."""
    p, model = c["lens"]["params"], c["lens"]["model"]
    f, cx, cy = (p[0], p[1], p[2]) if model in (0, 2, 3) else ((p[0] + p[1]) / 2, p[2], p[3])
    return {"R": lost.rot(c["q"]), "t": np.array(c["t"]), "f": f, "cx": cx, "cy": cy, "w": c["lens"]["width"], "h": c["lens"]["height"]}


def main():
    cut = sys.argv.index("--")
    dest, photos = Path(sys.argv[1]), Path(sys.argv[2])
    dest.mkdir(parents=True, exist_ok=True)
    meshes = []
    for arg in sys.argv[3:cut]:
        label, folder = arg.split("=", 1)
        cams = {c["name"]: c for c in json.loads((Path(folder) / "cameras.json").read_text())}
        P, I = look.geometry(Path(folder) / "mesh.glb")
        meshes.append((label, Path(folder), cams, P, I, look.normals(P, I)))
        print(f"{label}: {len(I):,} faces, {len(cams)} photos placed", flush=True)
    skins = []
    for label, folder, cams, *_ in meshes:
        Pt, It, Ct, tex = look.textured(folder / "mesh.glb")
        skins.append((label, cams, Pt, It, Ct, tex, look.normals(Pt, It)))
    for name in sys.argv[cut + 1:]:
        ph = Image.open(photos / name).convert("RGB")
        H = int(round(ph.height * look.W / ph.width))
        tiles = [("photo", np.asarray(ph.resize((look.W, H), Image.LANCZOS)))]
        for label, folder, cams, P, I, N in meshes:
            tiles.append((label if name in cams else f"{label}: not placed",
                          look.draw(P, N, camera(cams[name]), I=I)[0] if name in cams else np.full((H, look.W, 3), 255, np.uint8)))
        for label, cams, Pt, It, Ct, tex, Nt in skins:
            if name in cams:
                tiles.append((f"{label}, textured", look.draw(Pt, Nt, camera(cams[name]), I=It, colours=Ct, tex=tex)[0]))
        sheet = Image.new("RGB", (look.W * len(tiles), H + 40), "white")
        d = ImageDraw.Draw(sheet)
        for k, (label, im) in enumerate(tiles):
            sheet.paste(Image.fromarray(im[:H]), (k * look.W, 40))
            d.text((k * look.W + 10, 12), label, fill="black")
        sheet.save(dest / f"sheet-{Path(name).stem}.jpg", quality=85)
        print("drawn", name, flush=True)


if __name__ == "__main__":
    main()
