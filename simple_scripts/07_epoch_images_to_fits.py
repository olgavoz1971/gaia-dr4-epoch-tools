#!/usr/bin/env python3
"""
07 -- Gaia DR4 epoch images of one star -> one multi-extension FITS file.

    python 07_epoch_images_to_fits.py 5143716644019314304
    python 07_epoch_images_to_fits.py 5143716644019314304 --ccd AF5
    python 07_epoch_images_to_fits.py --file epoch_image_5143716644019314304.xml

With a source_id the downloaded VOTable is kept as epoch_image_<source_id>.xml
in the current folder; --file converts such a file again without downloading.

The DataLink product EPOCH_IMAGE is a VOTable with one row per transit. Each
row holds the de-biased CCD samples (electrons) of the windows read out around
the star: the Sky Mapper (sm_samples) and AF1..AF9 (af19_samples, one window
after the other). Window k has n_samp_al[k] x n_samp_ac[k] samples, stored with
the across-scan index running fastest, so each window is reshaped to
(along-scan, across-scan): in the FITS image NAXIS1 = across-scan samples,
NAXIS2 = along-scan samples. The arrays have a fixed length; a transit without
some window (n_samp = 0, e.g. no AF9) has masked padding at the end instead,
and that window is not written.

Output epoch_images_<source_id>.fits:
  primary HDU   no data; source_id, solution_id, ra0, dec0 from the VOTable PARAMs
  one image per transit and CCD, EXTNAME T<nnn>_<CCD> (e.g. T007_AF3), with
                header keywords copied from that transit's row (see KEYS below).
Keywords are only copied, never computed: there is no WCS. The pixels are not
square (sample sizes are in SAMP_AL / SAMP_AC, in mas) and the along-scan
direction rotates from transit to transit (SCANPA). Open with
`ds9 -multiframe epoch_images_<id>.fits` or step through the HDUs in Aladin.
"""
import argparse
import sys
import urllib.request

import numpy as np
from astropy.io import fits
from astropy.io.votable import parse_single_table

URL = ("https://gea.esac.esa.int/data-server/data?ID=Gaia+DR4+{}"
       "&RETRIEVAL_TYPE=EPOCH_IMAGE&LINKING_PARAMETER=SOURCE_ID")
CCDS = ["SM"] + [f"AF{i}" for i in range(1, 10)]   # order of the windows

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
ap.add_argument("--ccd", nargs="+", choices=CCDS, help="only these CCDs (default: all 10)")
ap.add_argument("--out", help="output FITS (default epoch_images_<source_id>.fits)")
args = ap.parse_args()
if not (args.source_id or args.file):
    sys.exit(__doc__)

# 1. get the VOTable
if args.file:
    src = args.file
else:
    src = f"epoch_image_{args.source_id}.xml"
    print("DataLink:", URL.format(args.source_id))
    with urllib.request.urlopen(URL.format(args.source_id), timeout=300) as r, open(src, "wb") as f:
        f.write(r.read())
    print("saved", src)
vot = parse_single_table(src)
params = {p.name: p for p in vot.params}
t = vot.array        # numpy masked record array: one row per transit
print(f"{len(t)} transits")


def value(x):
    """A FITS-safe scalar, or None if masked."""
    if np.ma.is_masked(x):
        return None
    x = x.item() if hasattr(x, "item") else x
    return x


# 2. primary HDU: the star
prim = fits.PrimaryHDU()
for key, name in (("SOURCEID", "source_id"), ("SOLUTION", "solution_id"),
                  ("RA0", "ra0"), ("DEC0", "dec0"), ("RELEASE", "release")):
    if name in params:
        p = params[name]
        prim.header[key] = (value(p.value), f"{name} [{p.unit}]" if p.unit else name)
prim.header["COMMENT"] = "Gaia DR4 EPOCH_IMAGE (DataLink), one image HDU per transit and CCD."
prim.header["COMMENT"] = "Image axes: NAXIS1 = across-scan samples, NAXIS2 = along-scan samples."
prim.header["COMMENT"] = "No WCS: samples are not square and the scan direction changes per transit."

# 3. one image per transit and CCD
hdus = [prim]
units = {f.name: f.unit for f in vot.fields}
for i, row in enumerate(t, 1):
    nal = np.asarray(row["n_samp_al"]).astype(int)
    nac = np.asarray(row["n_samp_ac"]).astype(int)
    samples = np.concatenate([np.ma.filled(np.ma.asarray(row["sm_samples"], dtype="f4"), np.nan),
                              np.ma.filled(np.ma.asarray(row["af19_samples"], dtype="f4"), np.nan)])
    # the arrays have a fixed size; a missing window (n_samp = 0, e.g. no AF9)
    # leaves masked padding at the end, which must be empty
    used = int(nal @ nac)
    if used > samples.size or not np.isnan(samples[used:]).all():
        print(f"transit {row['transit_id']}: windows need {used} of {samples.size} samples, "
              "unexpected layout: skipped")
        continue
    start = 0
    for k, ccd in enumerate(CCDS):
        n = nal[k] * nac[k]
        img = samples[start:start + n].reshape(nal[k], nac[k])
        start += n
        if n == 0 or (args.ccd and ccd not in args.ccd):
            continue
        h = fits.ImageHDU(img, name=f"T{i:03d}_{ccd}")
        h.header["BUNIT"] = "electron"
        h.header["CCD"] = (ccd, "CCD of this window")
        for key, col in TRANSIT_KEYS.items():
            v = value(row[col])
            if v is not None:
                h.header[key] = (v, col + (f" [{units[col]}]" if units[col] else ""))
        for key, col in WINDOW_KEYS.items():
            arr = np.ma.asarray(row[col])
            if arr.size == len(CCDS):
                v = value(arr[k])
                if v is not None:
                    h.header[key] = (v, col + (f" [{units[col]}]" if units[col] else ""))
        hdus.append(h)

sid = value(params["source_id"].value) if "source_id" in params else args.source_id
out = args.out or f"epoch_images_{sid}.fits"
fits.HDUList(hdus).writeto(out, overwrite=True)
print(f"{len(hdus) - 1} images -> {out}")
