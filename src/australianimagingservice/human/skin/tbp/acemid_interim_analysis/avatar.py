"""Paint the photodamage predictions onto the participant's Vectra 3D avatar.

Ported from ``texture_avatar.py``, ``paint_sundamage.py``, ``turntable_gif.py`` and
``make_avatar.sh`` of the ACEMID-Interim-Analysis repository.

Each mesh vertex is projected into every "B" view camera with that camera's ``.sfcm``
calibration (a pinhole projection that ignores the K1/K2 lens distortion, which is
negligible for these long-focal cameras), occlusion-tested with an Open3D ray cast, and
the visible, front-facing cameras vote, weighted by the square of how squarely each
faces the vertex. The raw avatar takes the colour of the photo at the projected pixel;
the sun-damage avatar takes the predicted severity, ``P(moderate) + 2 * P(severe)``, of
the tile covering it.

The session folder must hold ``<session>.tom`` (the 3D mesh), ``calib/*.sfcm`` (the
camera calibrations) and, for the raw avatar, the ``*B.jpg`` photos.
"""

import logging
import math
import typing as ty
from pathlib import Path

from fileformats.generic import Directory, File
from fileformats.image import Gif, Png
from fileformats.text import Csv
from pydra.compose import python, workflow

logger = logging.getLogger(__name__)

# The tiling grid: 5 columns across the width (a..e) and 9 rows down the height
N_COL, N_ROW = 5, 9
COL_LETTERS = "abcde"
# Cameras whose photos were rotated 90 deg CCW before tiling, the others were rotated
# 270. Keep in step with ROTATE_90_CCW_CAMERAS in tiling.py.
ROT90 = {
    "a1B",
    "a2B",
    "a5B",
    "a10B",
    "a13B",
    "a14B",
    "f1B",
    "f2B",
    "f5B",
    "f10B",
    "f13B",
    "f14B",
}
SEVERITY_COLOURS = ["#2C8A4A", "#E8A33D", "#C0392B"]  # mild, moderate, severe
UNSCORED_GREY = 0.75
# The avatar faces -Z in world coordinates, so an angle of pi looks at the front
VIEWS = {"front": math.pi, "left": math.pi / 2, "back": 0.0, "right": 3 * math.pi / 2}


def get_rotation(cam_b_name: str) -> int:
    """Degrees CCW the photo of a camera was rotated before tiling"""
    return 90 if cam_b_name in ROT90 else 270


def orig_to_rotated(
    u: float, v: float, W: int, H: int, angle: int
) -> tuple[ty.Any, ty.Any]:
    """Map a point in the original (W x H) image to the rotated image.

    Matches PIL ``Image.rotate(angle, expand=True)`` (CCW), whose output frame is
    (H x W) for both 90 and 270.
    """
    if angle == 90:  # (u,v) -> (v, W-1-u)
        return v, (W - 1 - u)
    else:  # 270 CCW: (u,v) -> (H-1-v, u)
        return (H - 1 - v), u


def cell_of(u_rot: float, v_rot: float, Wr: int, Hr: int) -> str:
    """The grid cell (e.g. "c4") of a point in the rotated image"""
    import numpy as np

    col = int(np.clip(u_rot // (Wr / N_COL), 0, N_COL - 1))
    row = int(np.clip(v_rot // (Hr / N_ROW), 0, N_ROW - 1))
    return f"{COL_LETTERS[col]}{row + 1}"


def severity_to_rgb(sev: ty.Any) -> ty.Any:
    """Map severities in [0, 2] to green (mild) -> amber (moderate) -> red (severe)"""
    import matplotlib.colors as mcolors
    import numpy as np

    cmap = mcolors.LinearSegmentedColormap.from_list("sev", SEVERITY_COLOURS)
    return cmap(np.clip(sev / 2.0, 0, 1))[..., :3]


def build_severity_grids(predictions: ty.Any) -> dict[str, dict[str, float]]:
    """Mean severity of each grid cell of each camera (keyed without the "B").

    ``predictions`` is a DataFrame with camera, grid_cell, p_moderate and p_severe
    columns.
    """
    sev = predictions["p_moderate"] * 1 + predictions["p_severe"] * 2
    grids: dict[str, dict[str, float]] = {}
    for (cam, cell), s in sev.groupby(
        [predictions["camera"], predictions["grid_cell"]]
    ):
        grids.setdefault(str(cam), {})[str(cell)] = float(s.mean())
    return grids


def normalise_prediction_columns(df: ty.Any) -> ty.Any:
    """Add a numeric ``pred`` (0/1/2) column, if there isn't one already.

    Accepts the output of PredictPhotodamage (``pred_photodamage`` strings) or of the
    study's ``04_infer_sundamage.py`` (numeric ``pred``), falling back to the argmax of
    the probabilities.
    """
    if "pred" not in df.columns:
        if "pred_photodamage" in df.columns:
            m = {"mild": 0, "moderate": 1, "severe": 2}
            df["pred"] = df["pred_photodamage"].str.lower().map(m)
        else:
            df["pred"] = df[["p_mild", "p_moderate", "p_severe"]].values.argmax(1)
    return df


def _default_tom(session_dir: Path) -> Path:
    return session_dir / (session_dir.name + ".tom")


def _load_mesh(tom_path: Path) -> tuple[ty.Any, ty.Any, ty.Any, ty.Any]:
    """Load the .tom mesh, returning the vertices, Open3D mesh, normals and ray scene"""
    import numpy as np
    import open3d as o3d

    from ._vendor.tom import load_tom_mesh

    V, F = load_tom_mesh(str(tom_path))  # type: ignore[no-untyped-call]
    logger.info("mesh: %d verts, %d faces", len(V), len(F))
    mesh = o3d.geometry.TriangleMesh()
    mesh.vertices = o3d.utility.Vector3dVector(V)
    mesh.triangles = o3d.utility.Vector3iVector(F.astype(np.int32))
    mesh.compute_vertex_normals()
    normals = np.asarray(mesh.vertex_normals)
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(o3d.t.geometry.TriangleMesh.from_legacy(mesh))
    return V, mesh, normals, scene


def _visible_vertices(
    cam: ty.Any, V: ty.Any, normals: ty.Any, scene: ty.Any, W: int, H: int
) -> tuple[ty.Any, ty.Any, ty.Any, ty.Any]:
    """Project the vertices into a camera and find those it sees.

    Returns the indices of the visible, front-facing (facing > 0.1), unoccluded
    vertices, the projected u and v of all vertices, and how squarely the camera faces
    each vertex.
    """
    import numpy as np
    import open3d as o3d

    from ._vendor.sfcm import quat_to_R

    R = quat_to_R(cam.quat, "wxyz")  # type: ignore[no-untyped-call]
    C = cam.pos
    fx, fy = cam.f_px
    Xc = (V - C) @ R.T
    depth = -Xc[:, 2]
    front = depth > 1
    u = cam.pp[0] + fx * Xc[:, 0] / depth
    v = cam.pp[1] - fy * Xc[:, 1] / depth
    inb = front & (u >= 0) & (u < W) & (v >= 0) & (v < H)
    dirc = C - V
    dirc /= np.linalg.norm(dirc, axis=1, keepdims=True) + 1e-9
    facing = (normals * dirc).sum(1)
    cand = inb & (facing > 0.1)
    if cand.sum() == 0:
        return np.array([], dtype=int), u, v, facing
    ci = np.where(cand)[0]
    d = V[ci] - C
    dist = np.linalg.norm(d, axis=1)
    rays = np.concatenate([np.repeat(C[None, :], len(ci), 0), d / dist[:, None]], 1)
    hit = scene.cast_rays(o3d.core.Tensor(rays.astype(np.float32)))["t_hit"].numpy()
    return ci[hit > (dist - 5.0)], u, v, facing


def _render_views(mesh: ty.Any, prefix: str) -> list[Png]:
    """Render front, left, back and right views of the mesh, unlit, on white"""
    import numpy as np
    import open3d as o3d

    r = o3d.visualization.rendering.OffscreenRenderer(900, 1400)
    r.scene.set_background([1, 1, 1, 1])
    mat = o3d.visualization.rendering.MaterialRecord()
    mat.shader = "defaultUnlit"
    r.scene.add_geometry("a", mesh, mat)
    bb = mesh.get_axis_aligned_bounding_box()
    ctr = bb.get_center()
    Rd = max(bb.get_extent()) * 1.25
    views = []
    for vname, ang in VIEWS.items():
        eye = [ctr[0] + Rd * np.sin(ang), ctr[1], ctr[2] + Rd * np.cos(ang)]
        r.setup_camera(45.0, ctr, eye, [0, 1, 0])
        out_path = Path.cwd() / f"{prefix}_{vname}.png"
        o3d.io.write_image(str(out_path), r.render_to_image())
        views.append(Png(out_path))
    return views


@python.define(outputs={"mesh_glb": File, "mesh_ply": File, "views": list[Png]})  # type: ignore[misc]
def TextureAvatar(
    session_dir: Directory,
    image_dir: Directory | None = None,
    tom_file: File | None = None,
) -> tuple[File, File, list[Png]]:
    """Build the photo-coloured 3D avatar (without the model's predictions).

    Parameters
    ----------
    session_dir
        The raw Vectra session folder, holding ``calib/*.sfcm``
    image_dir
        Folder of the ``<camera>B.jpg`` photos to colour the avatar with. Defaults to
        the session folder.
    tom_file
        The mesh, defaults to ``<session_dir>/<session>.tom``

    Returns
    -------
    mesh_glb, mesh_ply
        ``raw_avatar.glb`` and ``raw_avatar.ply``, the mesh with per-vertex colour
        (grey where no camera sees it)
    views
        ``raw_{front,left,back,right}.png``
    """
    import cv2
    import numpy as np
    import open3d as o3d

    from ._vendor.sfcm import load_calib_dir

    session = Path(session_dir)
    images = Path(image_dir) if image_dir is not None else session
    V, mesh, normals, scene = _load_mesh(
        Path(tom_file) if tom_file is not None else _default_tom(session)
    )
    cams = load_calib_dir(str(session / "calib"))
    use = [n for n in cams if n.endswith("B") and (images / f"{n}.jpg").exists()]
    logger.info("texturing from %d B-view photos in %s", len(use), images)

    acc = np.zeros((len(V), 3))
    wsum = np.zeros(len(V))
    for name in sorted(use):
        img = cv2.imread(str(images / f"{name}.jpg"))
        if img is None:
            continue
        H, W = img.shape[:2]
        ci, u, v, facing = _visible_vertices(cams[name], V, normals, scene, W, H)
        if len(ci) == 0:
            continue
        uu = np.clip(u[ci].astype(int), 0, W - 1)
        vv = np.clip(v[ci].astype(int), 0, H - 1)
        col = img[vv, uu][:, ::-1].astype(np.float64)  # BGR->RGB
        w = facing[ci] ** 2
        acc[ci] += col * w[:, None]
        wsum[ci] += w

    coloured = wsum > 0
    colours = np.full((len(V), 3), UNSCORED_GREY)
    colours[coloured] = (acc[coloured] / wsum[coloured, None]) / 255.0
    logger.info("coloured %d/%d verts", coloured.sum(), len(V))
    mesh.vertex_colors = o3d.utility.Vector3dVector(np.clip(colours, 0, 1))

    glb = Path.cwd() / "raw_avatar.glb"
    ply = Path.cwd() / "raw_avatar.ply"
    o3d.io.write_triangle_mesh(str(glb), mesh)
    o3d.io.write_triangle_mesh(str(ply), mesh)
    return File(glb), File(ply), _render_views(mesh, "raw")


@python.define(
    outputs={
        "mesh_glb": File,
        "mesh_ply": File,
        "vertex_severity": File,
        "views": list[Png],
        "panel": Png,
    }
)  # type: ignore[misc]
def PaintSundamage(
    session_dir: Directory,
    predictions: Csv,
    patient_id: str | None = None,
    tom_file: File | None = None,
) -> tuple[File, File, File, list[Png], Png]:
    """Colour the 3D avatar by the predicted sun-damage severity.

    Only the "B" cameras with both a calibration and predictions are used. The session
    photos aren't needed, as the severity is read from the prediction grid. Vertices
    no camera sees, or that fall on a tile rejected as non-skin, stay grey.

    Parameters
    ----------
    session_dir
        The raw Vectra session folder, holding ``calib/*.sfcm``
    predictions
        Per-tile predictions, with camera, grid_cell, p_mild, p_moderate and p_severe
        columns (e.g. from PredictPhotodamage)
    patient_id
        Only use the predictions of this patient, if the CSV holds several
    tom_file
        The mesh, defaults to ``<session_dir>/<session>.tom``

    Returns
    -------
    mesh_glb, mesh_ply
        ``sundamage_avatar.glb`` and ``sundamage_avatar.ply``
    vertex_severity
        ``vertex_severity.npy``, the severity (0-2, NaN if unscored) of each vertex
    views
        ``sundamage_{front,left,back,right}.png``
    panel
        ``sundamage_avatar_panel.png``, the four views with a colour bar and caption
    """
    import numpy as np
    import open3d as o3d
    import pandas as pd

    from ._vendor.sfcm import load_calib_dir

    session = Path(session_dir)
    df = pd.read_csv(
        predictions, dtype={"patient_id": str, "camera": str, "grid_cell": str}
    )
    if patient_id is not None and "patient_id" in df.columns:
        df = df[df["patient_id"] == patient_id].reset_index(drop=True)
        logger.info("%d tiles for patient %s", len(df), patient_id)
    df = normalise_prediction_columns(df)
    grids = build_severity_grids(df)
    logger.info(
        "predictions: %d tiles over %d cameras", len(df), df["camera"].nunique()
    )

    V, mesh, normals, scene = _load_mesh(
        Path(tom_file) if tom_file is not None else _default_tom(session)
    )
    cams = load_calib_dir(str(session / "calib"))
    use = [n for n in cams if n.endswith("B") and n[:-1] in grids]
    logger.info("using %d B-cameras with predictions", len(use))

    acc = np.zeros(len(V))
    wsum = np.zeros(len(V))
    for name in sorted(use):
        c = cams[name]
        W, H = c.width, c.height
        ci, u, v, facing = _visible_vertices(c, V, normals, scene, W, H)
        angle = get_rotation(name)
        grid = grids[name[:-1]]
        Wr, Hr = H, W  # rotated-expanded image dims
        for idx in ci:
            ur, vr = orig_to_rotated(u[idx], v[idx], W, H, angle)
            sev = grid.get(cell_of(ur, vr, Wr, Hr))
            if sev is None:  # tile rejected (no skin) -> no signal
                continue
            w = facing[idx] ** 2
            acc[idx] += sev * w
            wsum[idx] += w

    scored = wsum > 0
    sev_vert = np.full(len(V), np.nan)
    sev_vert[scored] = acc[scored] / wsum[scored]
    logger.info(
        "scored %d/%d verts, mean severity %.3f",
        scored.sum(),
        len(V),
        np.nanmean(sev_vert),
    )
    colours = np.full((len(V), 3), UNSCORED_GREY)
    colours[scored] = severity_to_rgb(sev_vert[scored])
    mesh.vertex_colors = o3d.utility.Vector3dVector(np.clip(colours, 0, 1))

    glb = Path.cwd() / "sundamage_avatar.glb"
    ply = Path.cwd() / "sundamage_avatar.ply"
    npy = Path.cwd() / "vertex_severity.npy"
    o3d.io.write_triangle_mesh(str(glb), mesh)
    o3d.io.write_triangle_mesh(str(ply), mesh)
    np.save(npy, sev_vert)
    views = _render_views(mesh, "sundamage")
    panel = _make_panel(views, sev_vert, df)
    return File(glb), File(ply), File(npy), views, panel


def _bg_to_white(img: ty.Any, bg: int = 235, tol: int = 12) -> ty.Any:
    """Replace the flat neutral-grey render background (R=G=B~bg) with white.

    Body colours and the darker unscored grey (~191) are untouched.
    """
    import numpy as np

    img = img.copy()
    neutral = (img.max(2).astype(int) - img.min(2).astype(int)) <= 6
    near_bg = np.abs(img.astype(int) - bg).max(2) <= tol
    img[neutral & near_bg] = 255
    return img


def _autocrop(img: ty.Any, bg: int = 235, pad: int = 12) -> ty.Any:
    """Trim the uniform background margin around the rendered body"""
    import numpy as np

    mask = np.abs(img.astype(int) - bg).max(2) > 8
    if not mask.any():
        return img
    ys, xs = np.where(mask)
    y0, y1 = max(ys.min() - pad, 0), min(ys.max() + pad + 1, img.shape[0])
    x0, x1 = max(xs.min() - pad, 0), min(xs.max() + pad + 1, img.shape[1])
    return img[y0:y1, x0:x1]


def _make_panel(views: list[Png], sev_vert: ty.Any, df: ty.Any) -> Png:
    """Front, left, back and right views with a severity colour bar and caption"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.colors as mcolors
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.cm import ScalarMappable
    from PIL import Image

    bg = (1, 1, 1)
    cmap = mcolors.LinearSegmentedColormap.from_list("sev", SEVERITY_COLOURS)
    order = list(VIEWS)
    imgs = [
        _autocrop(_bg_to_white(np.array(Image.open(v).convert("RGB"))), pad=3)
        for v in views
    ]
    aspects = [im.shape[1] / im.shape[0] for im in imgs]  # w/h per cropped body

    # Size the figure to the bodies so there's almost no dead space
    H_in = 6.2
    fig = plt.figure(figsize=(H_in * (sum(aspects) + 0.45), H_in), facecolor=bg)
    gs = fig.add_gridspec(
        1,
        4,
        width_ratios=aspects,
        wspace=0.0,
        left=0.005,
        right=0.86,
        top=0.80,
        bottom=0.02,
    )
    for i, (im, v) in enumerate(zip(imgs, order)):
        ax = fig.add_subplot(gs[0, i])
        ax.axis("off")
        ax.imshow(im)
        ax.set_title(v.capitalize(), fontsize=14, color="#1f3a2d")

    cax = fig.add_axes((0.90, 0.30, 0.013, 0.42))
    cb = fig.colorbar(ScalarMappable(norm=mcolors.Normalize(0, 2), cmap=cmap), cax=cax)
    cb.set_ticks([0, 1, 2])
    cb.set_ticklabels(["Mild", "Moderate", "Severe"])
    cb.ax.tick_params(labelsize=13)

    pct_sev = (df["pred"] == 2).mean() * 100
    pid = str(df["patient_id"].iloc[0]) if "patient_id" in df.columns else "unknown"
    ncam = df["camera"].nunique()
    fig.suptitle(
        f"Sun-damage prediction on the 3D avatar — patient {pid}\n"
        f"{len(df)} skin tiles · {ncam} B-view cameras · mean (prob-weighted) "
        f"severity {np.nanmean(sev_vert):.2f}/2 · {pct_sev:.0f}% tiles severe · "
        f"grey = non-skin / not scored",
        fontsize=12.5,
        color="#1f3a2d",
        y=0.97,
    )
    out_path = Path.cwd() / "sundamage_avatar_panel.png"
    fig.savefig(out_path, dpi=140, facecolor=bg)
    plt.close(fig)
    return Png(out_path)


def _colour_bar_strip(h: int, w: int = 180) -> ty.Any:
    """Vertical mild -> moderate -> severe colour bar as an (h, w, 3) uint8 array"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.colors as mcolors
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.cm import ScalarMappable

    cmap = mcolors.LinearSegmentedColormap.from_list("sev", SEVERITY_COLOURS)
    fig = plt.figure(figsize=(w / 100, h / 100), dpi=100)
    ax = fig.add_axes((0.07, 0.30, 0.10, 0.40))
    cb = fig.colorbar(ScalarMappable(norm=mcolors.Normalize(0, 2), cmap=cmap), cax=ax)
    cb.set_ticks([0, 1, 2])
    cb.set_ticklabels(["Mild", "Moderate", "Severe"])
    cb.ax.tick_params(labelsize=14)
    fig.patch.set_facecolor((235 / 255, 235 / 255, 235 / 255))  # match render bg
    fig.canvas.draw()
    buf = np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()  # type: ignore[attr-defined]
    plt.close(fig)
    return buf


@python.define(outputs={"gif": Gif})  # type: ignore[misc]
def TurntableGif(
    mesh: File,
    out_name: str = "turntable.gif",
    n_frames: int = 48,
    width: int = 640,
    height: int = 960,
    colour_bar: bool = True,
) -> Gif:
    """Render a GIF of the vertex-coloured mesh rotating 360 deg about the vertical.

    Parameters
    ----------
    mesh
        A vertex-coloured mesh (``.ply``)
    out_name
        Filename of the GIF
    n_frames
        Frames in the rotation (24 gives a smaller, faster GIF)
    width, height
        Size of the rendered body
    colour_bar
        Add a mild -> severe colour bar to the right of the body (turn off for the raw
        photo avatar)

    Returns
    -------
    gif
        The animation, 80 ms per frame, looping
    """
    import numpy as np
    import open3d as o3d
    from PIL import Image

    m = o3d.io.read_triangle_mesh(str(mesh))
    if not m.has_vertex_normals():
        m.compute_vertex_normals()
    r = o3d.visualization.rendering.OffscreenRenderer(width, height)
    r.scene.set_background([1, 1, 1, 1])
    mat = o3d.visualization.rendering.MaterialRecord()
    mat.shader = "defaultUnlit"
    r.scene.add_geometry("a", m, mat)
    bb = m.get_axis_aligned_bounding_box()
    ctr = bb.get_center()
    Rd = max(bb.get_extent()) * 1.25

    cbar = _colour_bar_strip(height) if colour_bar else None
    frames = []
    for k in range(n_frames):
        ang = 2 * np.pi * k / n_frames
        eye = [ctr[0] + Rd * np.sin(ang), ctr[1], ctr[2] + Rd * np.cos(ang)]
        r.setup_camera(45.0, ctr, eye, [0, 1, 0])
        body = np.asarray(r.render_to_image())
        frame = body if cbar is None else np.concatenate([body, cbar[:height]], axis=1)
        frames.append(Image.fromarray(frame))

    # A palette shared by all frames gives a smaller file without colour flicker
    pal = frames[len(frames) // 4].quantize(colors=96, method=Image.Quantize.FASTOCTREE)
    qframes = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    out_path = Path.cwd() / out_name
    qframes[0].save(
        out_path,
        save_all=True,
        append_images=qframes[1:],
        duration=80,
        loop=0,
        optimize=True,
        disposal=2,
    )
    return Gif(out_path)


@workflow.define(
    outputs=[
        "raw_avatar",
        "raw_views",
        "raw_turntable",
        "sundamage_avatar",
        "sundamage_views",
        "sundamage_panel",
        "sundamage_turntable",
        "vertex_severity",
    ]
)  # type: ignore[misc]
def AvatarVisualisation(
    session_dir: Directory,
    predictions: Csv,
    patient_id: str | None = None,
    image_dir: Directory | None = None,
    tom_file: File | None = None,
    n_frames: int = 48,
) -> tuple[File, list[Png], Gif, File, list[Png], Png, Gif, File]:
    """Build the raw and sun-damage 3D avatars of one participant, with turntable GIFs.

    The raw and sun-damage branches run in parallel.

    Parameters
    ----------
    session_dir
        The raw Vectra session folder (``<session>.tom``, ``calib/*.sfcm`` and
        ``*B.jpg``)
    predictions
        Per-tile predictions (e.g. from PredictPhotodamage)
    patient_id
        Only use the predictions of this patient, if the CSV holds several
    image_dir
        Folder of the ``<camera>B.jpg`` photos for the raw avatar, if not the session
        folder
    tom_file
        The mesh, defaults to ``<session_dir>/<session>.tom``
    n_frames
        Frames in each turntable GIF

    Returns
    -------
    raw_avatar, raw_views, raw_turntable
        The photo-coloured avatar (``.glb``), its four views and its GIF
    sundamage_avatar, sundamage_views, sundamage_panel, sundamage_turntable
        The severity-coloured avatar (``.glb``), its four views, the report panel and
        its GIF (with a colour bar)
    vertex_severity
        The severity of each vertex (``.npy``)
    """
    raw = workflow.add(
        TextureAvatar(session_dir=session_dir, image_dir=image_dir, tom_file=tom_file),
        name="texture",
    )
    sun = workflow.add(
        PaintSundamage(
            session_dir=session_dir,
            predictions=predictions,
            patient_id=patient_id,
            tom_file=tom_file,
        ),
        name="paint",
    )
    raw_gif = workflow.add(
        TurntableGif(
            mesh=raw.mesh_ply,
            out_name="raw_turntable.gif",
            n_frames=n_frames,
            colour_bar=False,
        ),
        name="raw_turntable",
    )
    sun_gif = workflow.add(
        TurntableGif(
            mesh=sun.mesh_ply,
            out_name="sundamage_turntable.gif",
            n_frames=n_frames,
            colour_bar=True,
        ),
        name="sundamage_turntable",
    )
    return (
        raw.mesh_glb,
        raw.views,
        raw_gif.gif,
        sun.mesh_glb,
        sun.views,
        sun.panel,
        sun_gif.gif,
        sun.vertex_severity,
    )


__all__ = [
    "get_rotation",
    "orig_to_rotated",
    "cell_of",
    "severity_to_rgb",
    "build_severity_grids",
    "normalise_prediction_columns",
    "TextureAvatar",
    "PaintSundamage",
    "TurntableGif",
    "AvatarVisualisation",
]
