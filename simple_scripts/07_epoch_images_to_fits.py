#!/usr/bin/env python3
"""
07 -- Gaia DR4 epoch images of one star -> FITS.

    python 07_epoch_images_to_fits.py 5143716644019314304 --cube AF5
    python 07_epoch_images_to_fits.py 5143716644019314304 --cube SM AF1 AF5
    python 07_epoch_images_to_fits.py 5143716644019314304
    python 07_epoch_images_to_fits.py --file epoch_image_5143716644019314304.xml --cube AF5

With a source_id the downloaded VOTable is kept as epoch_image_<source_id>.xml
in the current folder; --file converts such a file again without downloading.
For a quick look at all windows at once, see 08_epoch_images_overview.py.

The DataLink product EPOCH_IMAGE is a VOTable with one row per transit. Each
row holds the de-biased CCD samples (electrons) of the windows read out around
the star: the Sky Mapper (SM) and AF1..AF9. Each window becomes an image of
(along-scan x across-scan) samples: in FITS, NAXIS1 = across-scan samples,
NAXIS2 = along-scan samples (see read_epoch_images() in dr4_tools.py).
Transits are sorted by transit_id, which is time order.

--cube CCD   (best for ds9) epoch_images_<source_id>_<CCD>.fits:
  primary HDU  a cube, one slice per transit (NAXIS3 = transits): in ds9 one
               frame, step through the transits with Frame > Cube.
               A transit without that window gives an all-NaN slice.
  TRANSITS     a table, one row per slice: slice number, transit_id and the
               keywords listed below, for that CCD.
Without --cube: epoch_images_<source_id>.fits, one image HDU per transit and
CCD, EXTNAME T<nnn>_<CCD> (e.g. T007_AF3, nnn = position in time order), each
with its keywords in the header. Good for programs; in ds9 open one window
with  ds9 'epoch_images_<source_id>.fits[T007_AF3]'.

Values are only copied, never computed: there is no WCS. The samples are not
square (SAMP_AL x SAMP_AC mas, e.g. 59 x 177 mas in AF2-AF9) and the along-scan
direction rotates from transit to transit (SCANPA).
"""
import argparse
import sys

import numpy as np
from astropy.io import fits
from astropy.table import Table

from dr4_tools import CCDS, get_epoch_images, read_epoch_images

# FITS keyword <- VOTable column, one value per transit
TRANSIT_KEYS = {"TRANSIT": "transit_id", "CCD_ROW": "ccd_row", "G_CLASS": "g_class",
                "OBJ_TYPE": "object_type", "TR_AFLG": "transit_acq_flags",
                "TR_PFLG": "transit_proc_flags", "PLXF_AL": "parallax_factor_al",
                "PLXF_AC": "parallax_factor_ac"}
# FITS keyword <- VOTable column, one value per window (arrays of length 10)
WINDOW_KEYS = {"SCANPA": "scan_pos_angle", "BKG": "background", "BKG_ERR": "background_err",
               "GATE": "gates", "AL_WIN": "al_win_coord", "AC_WIN": "ac_win_coord",
               "SAMP_AL": "sample_size_al", "SAMP_AC": "sample_size_ac",
               "POS_AL": "sample_pos_al", "POS_AC": "sample_pos_ac",
               "SHEAR_AL": "shear_term_al", "SHEAR_AC": "shear_term_ac",
               "CCD_AFLG": "ccd_acq_flags", "AOCS": "aocs_update"}

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("source_id", nargs="?", type=int, help="Gaia DR4 source_id (downloaded via DataLink)")
ap.add_argument("--file", help="use an EPOCH_IMAGE VOTable already on disk instead")
ap.add_argument("--cube", nargs="+", choices=CCDS, metavar="CCD",
                help="one cube file per CCD given (SM, AF1 .. AF9)")
ap.add_argument("--ccd", nargs="+", choices=CCDS, metavar="CCD",
                help="without --cube: only these CCDs (default: all 10)")
args = ap.parse_args()
if not (args.source_id or args.file):
    sys.exit(__doc__)

vot, transits = read_epoch_images(get_epoch_images(args.source_id, args.file))
params = {p.name: p for p in vot.params}
units = {f.name: f.unit for f in vot.fields}
print(f"{len(transits)} transits")


def value(x):
    """A FITS-safe scalar, or None if masked."""
    if np.ma.is_masked(x):
        return None
    return x.item() if hasattr(x, "item") else x


sid = value(params["source_id"].value) if "source_id" in params else args.source_id


def keywords(row, k):
    """[(keyword, value, comment)] for the window of CCD number k in this transit."""
    out = [(key, value(row[col]), col) for key, col in TRANSIT_KEYS.items()]
    for key, col in WINDOW_KEYS.items():
        arr = np.ma.asarray(row[col])
        out.append((key, value(arr[k]) if arr.size == len(CCDS) else None, col))
    return [(key, v, col + (f" [{units[col]}]" if units[col] else "")) for key, v, col in out]


def star_header(header):
    for key, name in (("SOURCEID", "source_id"), ("SOLUTION", "solution_id"),
                      ("RA0", "ra0"), ("DEC0", "dec0"), ("RELEASE", "release")):
        if name in params:
            p = params[name]
            header[key] = (value(p.value), f"{name} [{p.unit}]" if p.unit else name)
    header["COMMENT"] = "Gaia DR4 EPOCH_IMAGE (DataLink), transits in time order."
    header["COMMENT"] = "Image axes: NAXIS1 = across-scan samples, NAXIS2 = along-scan samples."
    header["COMMENT"] = "No WCS: samples are not square and the scan direction changes per transit."


if args.cube:
    for ccd in args.cube:
        k = CCDS.index(ccd)
        shapes = {w[ccd].shape for row, w in transits if ccd in w}
        nal, nac = max(s[0] for s in shapes), max(s[1] for s in shapes)
        cube = np.full((len(transits), nal, nac), np.nan, dtype="f4")
        rows = []
        for i, (row, w) in enumerate(transits):
            if ccd in w:
                img = w[ccd]
                cube[i, :img.shape[0], :img.shape[1]] = img
            rows.append([i + 1, ccd in w] + [v for key, v, c in keywords(row, k)])
        prim = fits.PrimaryHDU(cube)
        prim.header["BUNIT"] = "electron"
        prim.header["CCD"] = (ccd, "CCD of these windows")
        star_header(prim.header)
        prim.header["COMMENT"] = "NAXIS3 = transits; per-slice values in the TRANSITS table."
        if len(shapes) > 1:
            prim.header["COMMENT"] = f"Window shapes differ {sorted(shapes)}: padded with NaN."
        kw = keywords(transits[0][0], k)
        names = ["SLICE", "HAS_WIN"] + [key for key, v, c in kw]
        # one column per keyword; a masked value becomes an empty cell
        cols = [np.ma.masked_values([np.nan if r[j] is None else r[j] for r in rows], np.nan)
                if any(r[j] is None for r in rows) else [r[j] for r in rows]
                for j in range(len(names))]
        tab = fits.table_to_hdu(Table(cols, names=names, masked=True))
        tab.name = "TRANSITS"
        for j, (key, v, comment) in enumerate(kw):
            tab.header[f"TTYPE{j + 3}"] = (key, comment)    # where each column came from
        out = f"epoch_images_{sid}_{ccd}.fits"
        fits.HDUList([prim, tab]).writeto(out, overwrite=True)
        n = sum(ccd in w for row, w in transits)
        print(f"{ccd}: cube {len(transits)} x {nal} x {nac} ({n} windows) -> {out}")
    sys.exit()

hdus = [fits.PrimaryHDU()]
star_header(hdus[0].header)
for i, (row, w) in enumerate(transits, 1):
    for k, ccd in enumerate(CCDS):
        if ccd not in w or (args.ccd and ccd not in args.ccd):
            continue
        h = fits.ImageHDU(w[ccd], name=f"T{i:03d}_{ccd}")
        h.header["BUNIT"] = "electron"
        h.header["CCD"] = (ccd, "CCD of this window")
        for key, v, comment in keywords(row, k):
            if v is not None:
                h.header[key] = (v, comment)
        hdus.append(h)
out = f"epoch_images_{sid}.fits"
fits.HDUList(hdus).writeto(out, overwrite=True)
print(f"{len(hdus) - 1} images -> {out}")
