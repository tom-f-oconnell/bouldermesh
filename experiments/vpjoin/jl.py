"""Shared helpers of the join experiment: the two models, a 3D point at any pixel of a placed photo (depth taken from
the photo's own triangulated points nearby), and photos of one model placed in the other from verified matches."""
import sqlite3
from pathlib import Path
import numpy as np
import pycolmap
from scipy.spatial import cKDTree

work = Path("/work")
P = 2147483647


def pose(im):
    T = im.cam_from_world() if callable(im.cam_from_world) else im.cam_from_world
    R = T.rotation.matrix()
    return R, np.asarray(T.translation, float)


class Model:
    def __init__(self, path):
        self.rec = pycolmap.Reconstruction(str(path))
        self.by = {self.rec.image(i).name: self.rec.image(i) for i in self.rec.reg_image_ids()}
        self._d = {}
        pts = np.array([p.xyz for p in self.rec.points3D.values()])
        self.size = float(np.linalg.norm(np.percentile(pts, 95, 0) - np.percentile(pts, 5, 0)))

    def centre(self, name):
        R, t = pose(self.by[name])
        return -R.T @ t

    def _depths(self, name):
        if name not in self._d:
            im = self.by[name]
            R, t = pose(im)
            xy = np.array([p.xy for p in im.points2D if p.has_point3D()])
            X = np.array([self.rec.point3D(p.point3D_id).xyz for p in im.points2D if p.has_point3D()])
            z = (R @ X.T).T[:, 2] + t[2] if len(X) else np.zeros(0)
            self._d[name] = (cKDTree(xy) if len(xy) >= 4 else None, z, R, t, self.rec.camera(im.camera_id))
        return self._d[name]

    def at(self, name, xy, radius=160.0, k=4, spread=1.25):
        """3D points at pixels xy (n, 2) of a placed photo, and which of them could be had: depth from the k nearest
        triangulated points of the photo, all within radius px and agreeing to within spread."""
        tree, z, R, t, cam = self._depths(name)
        xy = np.asarray(xy, float).reshape(-1, 2)
        if tree is None or not len(xy):
            return np.zeros((len(xy), 3)), np.zeros(len(xy), bool)
        d, j = tree.query(xy, k=k)
        zz = z[j]
        ok = (d[:, -1] < radius) & (zz.max(1) / np.maximum(zz.min(1), 1e-12) < spread) & (zz.min(1) > 0)
        w = 1.0 / np.maximum(d, 1.0)
        depth = (zz * w).sum(1) / w.sum(1)
        n = np.array([cam.cam_from_img(p) for p in xy])[:, :2]
        Xc = np.column_stack([n * depth[:, None], depth])
        return (R.T @ (Xc - t).T).T, ok


def matches(con, ids, a, b):
    """Verified matches between photos a and b of a database, as (keypoint index in a, in b)."""
    ia, ib = ids[a], ids[b]
    row = con.execute("SELECT rows, data FROM two_view_geometries WHERE pair_id=?", (ia * P + ib if ia < ib else ib * P + ia,)).fetchone()
    if not row or not row[0]:
        return np.zeros((0, 2), int)
    m = np.frombuffer(row[1], np.uint32).reshape(-1, 2).astype(int)
    return m if ia < ib else m[:, ::-1]


def keypoints(con, i):
    rows, cols, blob = con.execute("SELECT rows, cols, data FROM keypoints WHERE image_id=?", (i,)).fetchone()
    return np.frombuffer(blob, np.float32).reshape(rows, cols)[:, :2].astype(float)


def place(x2, X3, cam, max_error=8.0):
    """PnP: (rotation, centre, inliers, inlier mask) or None."""
    if len(x2) < 8:
        return None
    opt = pycolmap.AbsolutePoseEstimationOptions()
    opt.ransac.max_error = max_error
    r = pycolmap.estimate_and_refine_absolute_pose(np.asarray(x2, float), np.asarray(X3, float), cam, opt)
    if not r:
        return None
    R = r["cam_from_world"].rotation.matrix()
    return R, -R.T @ np.asarray(r["cam_from_world"].translation, float), int(r["num_inliers"]), np.asarray(r["inlier_mask"], bool)
