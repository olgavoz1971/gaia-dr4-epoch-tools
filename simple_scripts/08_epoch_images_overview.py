#!/usr/bin/env python3
"""
08 -- One picture of all Gaia DR4 epoch images of a star (a "contact sheet").

    python 08_epoch_images_overview.py 5143716644019314304
    python 08_epoch_images_overview.py --file epoch_image_5143716644019314304.xml

Writes epoch_images_<source_id>.png: one row per transit (in time order, top to
bottom), one column per CCD (SM, AF1 .. AF9). Needs matplotlib.

How to read it:
* Each window is drawn with its true size on the sky: along-scan (AL) is
  horizontal, across-scan (AC) vertical, in arcsec. The sample sizes are the
  median of sample_size_al / sample_size_ac over the transits that have them
  (some transits have no geometry in DataLink). A single star looks taller
  than wide: diffraction makes an image ~lambda/D wide in each direction, and
  Gaia's primary mirrors are 1.45 m (AL) x 0.5 m (AC), so star images are
  about 3x wider across-scan. SM (2x2-binned samples, longer
  window) is wider than the AF windows.
* Brightness: log scale, each window on its own scale (its faintest 5% to its
  maximum). Good for shapes, not for comparing fluxes between windows.
* The left label: transit number in time order and the scan position angle
  (scan_pos_angle, deg; "PA -" where DataLink gives none). The along-scan
  direction on the sky turns with this angle, so a companion moves around
  the star from row to row; "AL" is shown as stored, not flipped.
* An empty place: no window for that CCD in that transit (e.g. no AF9).
"""
import argparse
import sys

import numpy as np

from dr4_tools import CCDS, get_epoch_images, read_epoch_images

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:
    sys.exit("this script needs matplotlib:  pip install matplotlib")

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("source_id", nargs="?", type=int, help="Gaia DR4 source_id (downloaded via DataLink)")
ap.add_argument("--file", help="use an EPOCH_IMAGE VOTable already on disk instead")
ap.add_argument("--out", help="output PNG (default epoch_images_<source_id>.png)")
args = ap.parse_args()
if not (args.source_id or args.file):
    sys.exit(__doc__)

vot, transits = read_epoch_images(get_epoch_images(args.source_id, args.file))
sid = int({p.name: p for p in vot.params}["source_id"].value)
print(f"{len(transits)} transits")

# sample size per CCD (arcsec): median over the transits that give it
size = {}
for k, ccd in enumerate(CCDS):
    al = [row["sample_size_al"][k] for row, w in transits if not np.ma.is_masked(row["sample_size_al"][k])]
    ac = [row["sample_size_ac"][k] for row, w in transits if not np.ma.is_masked(row["sample_size_ac"][k])]
    size[ccd] = (np.median(al) / 1000, np.median(ac) / 1000)

# where each column goes (x, arcsec): width = n_samp_al * sample size AL
shape = {ccd: max((w[ccd].shape for row, w in transits if ccd in w), default=(0, 0)) for ccd in CCDS}
gap, label_w = 0.35, 4.0
x0, x = {}, label_w
for ccd in CCDS:
    x0[ccd] = x
    x += shape[ccd][0] * size[ccd][0] + gap
row_h = max(shape[c][1] * size[c][1] for c in CCDS) + gap
width, height = x, row_h * (len(transits) + 1)

fig = plt.figure(figsize=(width * 0.5, height * 0.5), dpi=100)
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, width)
ax.set_ylim(height, 0)
ax.axis("off")
ax.set_facecolor("white")

for ccd in CCDS:
    ax.text(x0[ccd] + shape[ccd][0] * size[ccd][0] / 2, row_h * 0.6, ccd,
            ha="center", va="center", fontsize=14, weight="bold")
ax.text(0.2, row_h * 0.35, f"Gaia DR4 {sid}", fontsize=12, weight="bold", va="center")
ax.text(0.2, row_h * 0.8, "epoch images, log scale per window; AL horizontal",
        fontsize=8, va="center")

for i, (row, w) in enumerate(transits, 1):
    y = row_h * i
    pa = row["scan_pos_angle"][0]
    pa = "PA -" if np.ma.is_masked(pa) else f"PA {float(pa):5.1f}"
    ax.text(0.2, y + row_h / 2, f"{i:3d}   {pa}", fontsize=12, va="center", family="monospace")
    for ccd in CCDS:
        if ccd not in w:
            continue
        img = w[ccd].T                      # rows = AC, columns = AL (horizontal)
        lo = np.nanpercentile(img, 5)
        z = np.log10(np.clip(img - lo, 1, None))
        z = z / np.nanmax(z) if np.nanmax(z) > 0 else z
        ext_al = img.shape[1] * size[ccd][0]
        ext_ac = img.shape[0] * size[ccd][1]
        ax.imshow(z, cmap="magma", vmin=0, vmax=1, interpolation="nearest", aspect="auto",
                  extent=(x0[ccd], x0[ccd] + ext_al, y + (row_h - gap + ext_ac) / 2,
                          y + (row_h - gap - ext_ac) / 2))

out = args.out or f"epoch_images_{sid}.png"
fig.savefig(out)
print(f"{len(transits)} rows x {len(CCDS)} CCDs -> {out}")
