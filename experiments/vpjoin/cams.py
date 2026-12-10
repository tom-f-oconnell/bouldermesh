"""A model's cameras as plain json for look.py: [{name, R, t, f, cx, cy, w, h}] (pinhole terms only).   Usage: cams.py <model> <out json>"""
import json, sys
import pycolmap
r = pycolmap.Reconstruction(sys.argv[1]); out = []
for i in r.reg_image_ids():
    im = r.image(i); c = r.camera(im.camera_id); T = im.cam_from_world()
    out.append({"name": im.name, "R": T.rotation.matrix().tolist(), "t": T.translation.tolist(), "f": float(c.mean_focal_length()),
                "cx": float(c.principal_point_x), "cy": float(c.principal_point_y), "w": c.width, "h": c.height})
json.dump(out, open(sys.argv[2], "w"))
print(len(out), "cameras")
