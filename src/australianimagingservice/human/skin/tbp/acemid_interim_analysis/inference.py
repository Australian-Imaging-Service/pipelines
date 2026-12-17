"""Predict photodamage (sun damage) and pigmentation from skin tiles.

Ported from ``src/run_inference.py`` of the ACEMID-Interim-Analysis repository, which
runs the Photodamage DermLIP MTL v4 model. The model is a CLIP-style ViT-B/16 (DermLIP)
with two 3-way heads, photodamage (mild/moderate/severe) and pigmentation
(low/medium/high), applied to paired colour and greyscale views of each tile.

The model weights (``best.pt``, with its ``config.json``) are not distributed with this
package and must be supplied.
"""

import logging
import re
import typing as ty
from pathlib import Path

from fileformats.application import Json
from fileformats.generic import Directory, File
from fileformats.text import Csv
from pydra.compose import python

logger = logging.getLogger(__name__)

# CLIP / DermLIP normalisation, which MUST match training
CLIP_MEAN = (0.48145466, 0.4578275, 0.40821073)
CLIP_STD = (0.26862954, 0.26130258, 0.27577711)

PHOTODAMAGE_CLASSES = ["mild", "moderate", "severe"]
PIGMENTATION_CLASSES = ["low", "medium", "high"]

# <patient_id>_<camera>B_<cell>.jpg (the patient ID may contain hyphens, letters,
# digits and, for tiles from TilePreparation, "<guid>_<timestamp>")
TILE_NAME_RE = re.compile(
    r"^(?P<pid>.+?)_(?P<cam>[A-Za-z]?\d+)B_(?P<cell>[A-Za-z]?\d+)\.jpg$", re.I
)

TILE_COLUMNS = [
    "tile",
    "patient_id",
    "camera",
    "grid_cell",
    "p_mild",
    "p_moderate",
    "p_severe",
    "pred_photodamage",
    "pg_low",
    "pg_medium",
    "pg_high",
    "pred_pigmentation",
]


def parse_tile_name(fname: str) -> tuple[str, str | None, str | None]:
    """Split a tile filename into its patient ID, camera (without the "B") and cell.

    Falls back to taking everything before the first underscore as the patient ID, with
    the camera and cell unknown, if the name doesn't match.
    """
    m = TILE_NAME_RE.match(fname)
    if m:
        return m.group("pid"), m.group("cam"), m.group("cell")
    return fname.split("_", 1)[0], None, None


@python.define(outputs={"dual_stream_dir": Directory})  # type: ignore[misc]
def MakeDualStreamTiles(tiles_dir: Directory) -> Directory:
    """Stack each colour tile above a greyscale copy of itself.

    The model expects 693 x 1156 px tiles with the colour image in the top half and a
    greyscale version in the bottom half, which is what a 5 x 9 tile of a portrait
    WB360 photo (3465 x 5202 px) stacked above a copy of itself gives. The greyscale
    half is made with Pillow's "L" (ITU-R 601-2 luma) conversion.

    NB: The original repository doesn't include the step that made the tiles the model
    was trained and run on, so check this conversion against it before relying on the
    predictions.

    Parameters
    ----------
    tiles_dir
        Directory of colour tiles (from TilePreparation). Tiles in ``QC_FAIL``
        subdirectories are ignored.

    Returns
    -------
    dual_stream_dir
        The stacked tiles, with the same filenames
    """
    from PIL import Image

    out_dir = Path.cwd() / Path(tiles_dir).name
    out_dir.mkdir()
    for tile in sorted(Path(tiles_dir).glob("*.jpg")):
        with Image.open(tile) as im:
            colour = im.convert("RGB")
        grey = colour.convert("L").convert("RGB")
        stacked = Image.new("RGB", (colour.width, colour.height * 2))
        stacked.paste(colour, (0, 0))
        stacked.paste(grey, (0, colour.height))
        stacked.save(out_dir / tile.name, format="JPEG", quality=95, subsampling=0)
    return Directory(out_dir)


@python.define(outputs={"per_tile": Csv})  # type: ignore[misc]
def PredictPhotodamage(
    tiles_dir: Directory,
    checkpoint: File,
    model_config: Json | None = None,
    batch_size: int = 128,
    num_workers: int = 4,
    gpu: int = 0,
    limit: int = 0,
) -> Csv:
    """Score every tile with the photodamage model.

    Parameters
    ----------
    tiles_dir
        Directory of 693 x 1156 px JPEG tiles, colour on the top half and greyscale on
        the bottom, named ``<patient_id>_<camera>B_<grid_cell>.jpg``. It is searched
        recursively, skipping ``QC_FAIL`` directories.
    checkpoint
        The fine-tuned model weights (``best.pt``)
    model_config
        The ``config.json`` the model was trained with, which selects its architecture.
        Defaults to the ``config.json`` next to the checkpoint, if there is one,
        otherwise the dual-stream DermLIP defaults.
    batch_size
        Tiles per inference batch
    num_workers
        Data-loader worker processes
    gpu
        GPU index to use, ignored if CUDA isn't available
    limit
        Only score the first N tiles (a quick smoke test), 0 for all

    Returns
    -------
    per_tile
        ``per_tile_predictions.csv``, one row per tile: tile, patient_id, camera,
        grid_cell, the photodamage (p_*) and pigmentation (pg_*) probabilities, and
        the argmax class of each head
    """
    import json

    import pandas as pd
    import torch
    from PIL import Image
    from torch.utils.data import DataLoader, Dataset
    from torchvision.transforms import functional as TF

    from ._vendor.photodamage_models import build_model

    def prep_half(img: ty.Any) -> ty.Any:
        img = TF.resize(img, (256, 256))
        img = TF.center_crop(img, 224)
        return TF.normalize(TF.to_tensor(img), CLIP_MEAN, CLIP_STD)

    class TileDataset(Dataset):  # type: ignore[type-arg]
        def __init__(self, files: list[Path]):
            self.files = files

        def __len__(self) -> int:
            return len(self.files)

        def __getitem__(self, i: int) -> tuple[ty.Any, ty.Any, str]:
            f = self.files[i]
            img = Image.open(f).convert("RGB")
            w, h = img.size
            colour = prep_half(img.crop((0, 0, w, h // 2)))
            gray = prep_half(img.crop((0, h // 2, w, h)))
            return colour, gray, f.name

    files = sorted(
        p
        for p in Path(tiles_dir).rglob("*")
        if p.suffix.lower() in (".jpg", ".jpeg") and "QC_FAIL" not in p.parts
    )
    if limit:
        files = files[:limit]
    if not files:
        raise FileNotFoundError(f"No .jpg tiles found under {tiles_dir}")

    device = torch.device(f"cuda:{gpu}" if torch.cuda.is_available() else "cpu")
    if model_config is None:
        cfg_path = Path(checkpoint).parent / "config.json"
        cfg = json.loads(cfg_path.read_text()) if cfg_path.exists() else {}
    else:
        cfg = json.loads(Path(model_config).read_text())
    dual = cfg.get("input_mode", "dual-stream") == "dual-stream"
    model = build_model(
        cfg.get("backbone", "dermlip"),
        mode=cfg.get("mode", "full"),
        dual_stream=dual,
        fusion=cfg.get("fusion", "modality-embed"),
        use_pre_projection=cfg.get("use_pre_projection", False),
        head_dropout=cfg.get("head_dropout", 0.2),
        n_photodamage=3,
        n_pigmentation=3,
    )
    ckpt = torch.load(Path(checkpoint), map_location="cpu")
    model.load_state_dict(ckpt["model"] if "model" in ckpt else ckpt)
    model.eval().to(device)
    logger.info(
        "Scoring %d tiles under %s on %s (dual_stream=%s)",
        len(files),
        tiles_dir,
        device,
        dual,
    )

    loader = DataLoader(
        TileDataset(files),
        batch_size=batch_size,
        shuffle=False,
        num_workers=num_workers,
        pin_memory=True,
    )
    rows = []
    with torch.no_grad():
        for colour, gray, names in loader:
            colour = colour.to(device, non_blocking=True)
            gray = gray.to(device, non_blocking=True)
            logit_p, logit_g = model(colour, gray) if dual else model(colour)
            pp = logit_p.softmax(-1).cpu().numpy()
            pg = logit_g.softmax(-1).cpu().numpy()
            for name, prob_p, prob_g in zip(names, pp, pg):
                pid, cam, cell = parse_tile_name(name)
                rows.append(
                    {
                        "tile": name,
                        "patient_id": pid,
                        "camera": cam,
                        "grid_cell": cell,
                        "p_mild": prob_p[0],
                        "p_moderate": prob_p[1],
                        "p_severe": prob_p[2],
                        "pred_photodamage": PHOTODAMAGE_CLASSES[int(prob_p.argmax())],
                        "pg_low": prob_g[0],
                        "pg_medium": prob_g[1],
                        "pg_high": prob_g[2],
                        "pred_pigmentation": PIGMENTATION_CLASSES[int(prob_g.argmax())],
                    }
                )
    out_path = Path.cwd() / "per_tile_predictions.csv"
    pd.DataFrame(rows, columns=TILE_COLUMNS).to_csv(out_path, index=False)
    return Csv(out_path)


@python.define(outputs={"per_patient": Csv})  # type: ignore[misc]
def AggregatePatientSeverity(per_tile: Csv) -> Csv:
    """Summarise the tile predictions of each patient.

    The severity score is the mean probability-weighted photodamage class,
    ``P(moderate) + 2 * P(severe)`` in [0, 2], and the pigmentation score likewise
    ``P(medium) + 2 * P(high)``.

    Returns
    -------
    per_patient
        ``per_patient_severity.csv``, one row per patient, sorted by descending severity
        score: patient_id, n_tiles, the mean photodamage probabilities, severity_score,
        modal_class, the fraction of tiles predicted in each photodamage class, the
        mean pigmentation probabilities and pigmentation_score
    """
    import pandas as pd

    tile_df = pd.read_csv(per_tile, dtype={"patient_id": str})
    agg = []
    for pid, g in tile_df.groupby("patient_id"):
        n = len(g)
        mp = g[["p_mild", "p_moderate", "p_severe"]].mean()
        mg = g[["pg_low", "pg_medium", "pg_high"]].mean()
        pc = g["pred_photodamage"].value_counts()
        agg.append(
            {
                "patient_id": pid,
                "n_tiles": n,
                "mean_p_mild": mp["p_mild"],
                "mean_p_moderate": mp["p_moderate"],
                "mean_p_severe": mp["p_severe"],
                "severity_score": mp["p_moderate"] + 2 * mp["p_severe"],
                "modal_class": g["pred_photodamage"].mode().iloc[0],
                "frac_mild": pc.get("mild", 0) / n,
                "frac_moderate": pc.get("moderate", 0) / n,
                "frac_severe": pc.get("severe", 0) / n,
                "mean_pg_low": mg["pg_low"],
                "mean_pg_medium": mg["pg_medium"],
                "mean_pg_high": mg["pg_high"],
                "pigmentation_score": mg["pg_medium"] + 2 * mg["pg_high"],
            }
        )
    pat_df = pd.DataFrame(agg).sort_values("severity_score", ascending=False)
    out_path = Path.cwd() / "per_patient_severity.csv"
    pat_df.to_csv(out_path, index=False)
    logger.info(
        "Patient severity_score: mean=%.3f median=%.3f range %.3f-%.3f",
        pat_df["severity_score"].mean(),
        pat_df["severity_score"].median(),
        pat_df["severity_score"].min(),
        pat_df["severity_score"].max(),
    )
    return Csv(out_path)


@python.define(outputs={"out_file": Csv})  # type: ignore[misc]
def ConcatenateCsvs(in_files: list[Csv], filename: str) -> Csv:
    """Concatenate CSVs with the same columns into ``filename``"""
    import pandas as pd

    out_path = Path.cwd() / filename
    pd.concat(
        [pd.read_csv(f, dtype={"patient_id": str}) for f in in_files],
        ignore_index=True,
    ).to_csv(out_path, index=False)
    return Csv(out_path)


__all__ = [
    "parse_tile_name",
    "MakeDualStreamTiles",
    "PredictPhotodamage",
    "AggregatePatientSeverity",
    "ConcatenateCsvs",
]
