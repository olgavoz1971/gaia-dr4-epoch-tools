"""
dr4_tools.py -- the few small functions the simple scripts share.

Every function is short and commented. Read them in this order:
    hp_address()      source_id -> HEALPix address string        (used by 01)
    find_region()     address  -> region folder name             (used by 01, 03)
    load_file_list()  the list of all 33,470 parquet files       (used by 01, 03)
    read_footer()     the "table of contents" of a parquet file  (used by 02, 03)
    read_epoch_images()  DataLink EPOCH_IMAGE -> CCD windows       (used by 07, 08)

Only the Python standard library and pyarrow are needed here (plus numpy and
astropy for the epoch images).
"""
import io
import os
import struct
import urllib.request

import pyarrow.parquet as pq

CDN = "https://cdn.gea.esac.esa.int/"
EPOCH_DIR = "Gaia/gdr4/Photometry/EpochPhotometry/"
SIZES_URL = CDN + EPOCH_DIR + "_data_file_sizes.txt"     # list of all files + sizes, 2.6 MB
SIZES_CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_data_file_sizes.txt")


# ------------------------------------------------------------------ source_id -> region
def hp_address(source_id):
    """
    Gaia source_id -> HEALPix address, e.g. 1934920562560809728 -> '3112310130000'.

    The top bits of every Gaia source_id are the HEALPix pixel (level 12, NESTED)
    in which the star sits:  pixel = source_id // 2**35.

    HEALPix starts with 12 "base faces" (0..11); every level splits each pixel
    in 4 (children 0,1,2,3). So a level-12 pixel = 1 face digit + 12 digits 0..3.
    We write the face in hex (0..9, A, B) so it is always one character.
    """
    pixel = source_id >> 35                 # same as source_id // 2**35
    face = pixel // 4**12                   # 0..11
    inside = pixel % 4**12                  # position inside that face
    digits = ""
    for level in range(12):                 # 12 base-4 digits, coarse -> fine
        digits = str(inside % 4) + digits
        inside //= 4
    return format(face, "X") + digits


def find_region(source_id, regions):
    """
    The parquet folders are named after HEALPix addresses of different lengths
    (dense sky = finer split). The region of a star is the folder name its
    address starts with. In DR4 the 1,788 regions tile the sky exactly once,
    so there is exactly one match; we still take the longest, to be safe.
    """
    address = hp_address(source_id)
    matches = [r for r in regions if address.startswith(r)]
    if not matches:
        raise ValueError(f"no region found for source_id {source_id}")
    return max(matches, key=len)


# ------------------------------------------------------------------ list of files
def load_file_list():
    """
    Returns a list of (path, size_in_bytes) for all epoch-photometry files, e.g.
    ('data/region=3112/sector_002/EpochPhotometry_3112_002_001.parquet', 232583812).
    Downloads ESA's _data_file_sizes.txt once (2.6 MB) and keeps a local copy.
    """
    if not os.path.exists(SIZES_CACHE):
        print(f"downloading the file list once: {SIZES_URL}")
        urllib.request.urlretrieve(SIZES_URL, SIZES_CACHE)
    files = []
    for line in open(SIZES_CACHE):
        path, size = line.rstrip("\n").split("\t")
        files.append((path.removeprefix("./"), int(size)))
    return files


def region_of_path(path):
    """'data/region=3112/sector_002/X.parquet' -> '3112'"""
    return path.split("region=")[1].split("/")[0]


def url_of_path(path):
    return CDN + EPOCH_DIR + path


# ------------------------------------------------------------------ parquet footer
def read_footer(path_or_url):
    """
    Read ONLY the footer of a parquet file (local file or https URL).

    A parquet file ends like this:
        ... data ... | footer (table of contents) | 4 bytes: footer length | 'PAR1'
    So we read the last 8 bytes, learn the footer length, then read the footer.
    For a 230 MB Gaia file the footer is only ~16 KB: two tiny downloads.

    Returns (pyarrow FileMetaData, footer_size_in_bytes).
    """
    if path_or_url.startswith("http"):
        tail = _http_range(path_or_url, "-8")                   # last 8 bytes
        n = struct.unpack("<i", tail[:4])[0]
        footer = _http_range(path_or_url, f"-{n + 8}")[:n]      # footer itself
    else:
        with open(path_or_url, "rb") as f:
            f.seek(-8, os.SEEK_END)
            tail = f.read(8)
            n = struct.unpack("<i", tail[:4])[0]
            f.seek(-8 - n, os.SEEK_END)
            footer = f.read(n)
    if tail[4:] != b"PAR1":
        raise ValueError("this is not a parquet file")
    # pyarrow wants something that looks like a whole parquet file:
    # magic + footer + length + magic is enough to decode the footer.
    metadata = pq.read_metadata(io.BytesIO(b"PAR1" + footer + tail))
    return metadata, n


def _http_range(url, byte_range):
    """Download only part of a file (HTTP Range request). '-8' = last 8 bytes."""
    req = urllib.request.Request(url, headers={"Range": f"bytes={byte_range}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def source_id_range(metadata, row_group=None):
    """min and max source_id of the whole file, or of one row group, from the footer."""
    col = metadata.schema.to_arrow_schema().get_field_index("source_id")
    groups = range(metadata.num_row_groups) if row_group is None else [row_group]
    lo = min(metadata.row_group(g).column(col).statistics.min for g in groups)
    hi = max(metadata.row_group(g).column(col).statistics.max for g in groups)
    return lo, hi


# ------------------------------------------------------------------ units
def add_units(table, kv_metadata):
    """
    Gaia DR4 parquet files carry a VOTable header (units + descriptions) in the
    footer, under the key 'IVOA.VOTable-Parquet.content'. Copy them onto an
    astropy Table. kv_metadata = FileMetaData.metadata or pyarrow schema.metadata.
    """
    from astropy.io.votable import parse
    content = (kv_metadata or {}).get(b"IVOA.VOTable-Parquet.content")
    if content is None:
        return table
    for field in parse(io.BytesIO(content)).get_first_table().fields:
        if field.name in table.colnames:
            if field.unit is not None:
                table[field.name].unit = field.unit
            table[field.name].description = field.description
    return table


# ------------------------------------------------------------------ VOTable output
PHOTCAL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "photcal_borrowed_from_datalink_gdr4.xml")
NO_DATA_COMMENT = "<!-- Metadata-only TABLE - no DATA element -->"


def write_votable(table, kv_metadata, out, binary=False, photcal=True, as_params=(), title=None,
                  table_name=None):
    """
    Write the rows of one star as a VOTable whose header is ESA's, unchanged.

    1. HEADER: the VOTable that ESA stored in the parquet footer
       ('IVOA.VOTable-Parquet.content'), kept as TEXT, byte for byte: RESOURCE,
       TIMESYS, PARAMs, FIELDs with units, UCDs, utypes, descriptions.
       We never parse and re-serialise it (that would let a library add or
       change attributes).
    2. PHOTCAL (photcal=True): the parquet footer has NO photometric
       annotation. ESA's DataLink service has it: three PHOTCAL groups (G, BP,
       RP: filter id, zero-point flux, magnitude system, wavelength).
       As a documented last resort we insert those groups exactly as DataLink
       ships them, from photcal_borrowed_from_datalink_gdr4.xml (provenance
       inside). They are NOT ours and NOT corrected, oddities included.
       Their FIELDref elements point to FIELD IDs, which the footer FIELDs do
       not have; so ID="<name>" is added to exactly the 16 referenced FIELDs,
       as DataLink itself does. These are the only two additions.
       Layout only: inserted lines are indented like the footer (2 spaces per
       level) and BINARY2 base64 is wrapped at 76 characters. Whitespace
       between XML elements and inside base64 carries no information.
    3. DATA: the rows, encoded by astropy (TABLEDATA, or BINARY2 if
       binary=True), put where the footer says "Metadata-only TABLE - no DATA
       element" (that comment is replaced, since the table now has data).
    Optional, both off by default (used for one-VOTable-per-star output):
    4. as_params=("source_id", ...): a column whose value is the same in every
       row becomes a PARAM, as in ESA's DataLink responses. The FIELD element
       is turned into a PARAM element in place: ESA's name, datatype, UCD and
       DESCRIPTION are kept as they are, only value="..." is added. If the
       values differ, ValueError.
    5. title="...": a <DESCRIPTION> for the whole document, put first in
       <VOTABLE>. ESA's TABLE name and DESCRIPTION are not touched.
    6. table_name="...": replaces the value of ESA's TABLE name attribute
       ("epoch_photometry"); the TABLE's DESCRIPTION stays ESA's.
    """
    import re

    content = (kv_metadata or {}).get(b"IVOA.VOTable-Parquet.content")
    if content is None:
        raise ValueError("no VOTable header in this parquet file")
    header = content.decode("utf-8")
    if header.count(NO_DATA_COMMENT) != 1:
        raise ValueError("unexpected footer layout: cannot place the DATA element")

    # --- 4. constant columns -> PARAMs (FIELD element rewritten in place)
    for name in as_params:
        values = set(table[name].tolist())
        if len(values) != 1:
            raise ValueError(f"{name} is not constant ({len(values)} values): cannot be a PARAM")
        value = values.pop()
        m = re.search(rf'<FIELD name="{name}"(.*?)>(.*?)</FIELD>', header, re.S)
        if m is None:
            raise ValueError(f"footer has no FIELD {name}")
        attrs = m.group(1)                                  # ESA's attributes, one per line
        pad = re.findall(r"\n( *)\S", attrs)
        sep = "\n" + pad[-1] if pad else " "
        header = header.replace(m.group(0),
                                f'<PARAM name="{name}"{attrs}{sep}value="{value}">{m.group(2)}</PARAM>')
    if as_params:
        table = table[[c for c in table.colnames if c not in as_params]]

    # --- 5. a title for the whole document
    if title:
        from xml.sax.saxutils import escape
        end = header.index(">", header.index("<VOTABLE")) + 1
        header = header[:end] + f"\n  <DESCRIPTION>{escape(title)}</DESCRIPTION>" + header[end:]

    # --- 6. a name for the TABLE
    if table_name:
        from xml.sax.saxutils import quoteattr
        m = re.findall(r'<TABLE name="[^"]*"', header)
        if len(m) != 1:
            raise ValueError("footer has no unique named TABLE")
        header = header.replace(m[0], f"<TABLE name={quoteattr(table_name)}")

    # --- 3. encode the rows with astropy (only the <DATA> part is kept)
    data_block = encode_data(header, table, binary)

    # --- 2. borrowed PHOTCAL groups + the FIELD IDs their FIELDrefs need
    insert = data_block
    if photcal:
        borrowed = open(PHOTCAL_FILE, encoding="utf-8").read()
        groups = borrowed[borrowed.index("<GROUP"):].rstrip() + "\n"
        for name in sorted(set(re.findall(r'<FIELDref ref="([^"]+)"', groups))):
            tag = f'<FIELD name="{name}"'
            if header.count(tag) != 1:
                raise ValueError(f"footer has no unique FIELD {name}")
            header = header.replace(tag, f'<FIELD ID="{name}" name="{name}"')
        insert = groups + data_block

    # --- 1. ESA's header text with the DATA (and PHOTCAL) in place.
    # The footer indents 2 spaces per level (TABLE children at 6 spaces); the
    # inserted lines get the same indentation. Only leading spaces change:
    # every element line itself stays as DataLink / astropy wrote it.
    with open(out, "w", encoding="utf-8") as f:
        f.write(header.replace(NO_DATA_COMMENT, _indent(insert, TABLE_CHILD_INDENT).lstrip(" ")))


# VOTable datatype -> numpy type (VOTable 1.4, section 2.1)
VOTABLE_TO_NUMPY = {"boolean": "bool", "unsignedByte": "uint8", "short": "int16",
                    "int": "int32", "long": "int64", "float": "float32",
                    "double": "float64", "char": "U", "unicodeChar": "U"}


def encode_data(header_xml, table, binary=False):
    """
    Encode the rows of `table` as a VOTable <DATA>...</DATA> block, using
    astropy, for the FIELDs declared in `header_xml` (a VOTable without data).
    Only the <DATA> block of astropy's output is returned and used, so astropy
    never touches the header.
    """
    import warnings
    import numpy as np
    from astropy.io.votable import parse

    if isinstance(header_xml, str):
        header_xml = header_xml.encode("utf-8")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")      # e.g. 'Angstrom' in ESA's PHOTCAL
        votable = parse(io.BytesIO(header_xml))
    element = votable.get_first_table()
    element.create_arrays(nrows=len(table))
    declared = {f.name: f.datatype for f in element.fields}
    for name in element.array.dtype.names:
        column = table[name]
        if column.dtype == object:     # variable-length arrays (the *_flags columns):
            # astropy wants masked cells, of exactly the type the FIELD declares:
            # BINARY2 writes the bytes as they are, so int64 cells under an
            # 'int' (32-bit) FIELD would corrupt the stream.
            numpy_type = VOTABLE_TO_NUMPY[declared[name]]
            for i, cell in enumerate(column):
                element.array.data[name][i] = np.ma.masked_array(
                    np.asarray(cell, dtype=numpy_type), mask=np.ma.getmaskarray(cell))
            continue
        element.array[name] = column
        if hasattr(column, "mask"):
            element.array.mask[name] = column.mask
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        votable.to_xml(buffer, tabledata_format="binary2" if binary else None)
    encoded = buffer.getvalue().decode("utf-8")
    return encoded[encoded.index("<DATA>"):encoded.index("</DATA>") + len("</DATA>")]


TABLE_CHILD_INDENT = 6          # column of <FIELD> in ESA's footer
_DEPTH = {"GROUP": 0, "/GROUP": 0, "DATA": 0, "/DATA": 0,
          "TABLEDATA": 1, "/TABLEDATA": 1, "BINARY2": 1, "/BINARY2": 1,
          "TR": 2, "/TR": 2, "STREAM": 2, "/STREAM": 2}


def _indent(block, base):
    """Re-indent inserted lines, 2 spaces per level, starting at `base` spaces.
    GROUP children (DESCRIPTION, FIELDref, PARAM) are one level in; TD cells
    and base64 lines of a STREAM are three levels in (inside DATA/TABLEDATA/TR)."""
    lines = []
    for line in block.strip("\n").splitlines():
        text = line.strip()
        if text and not text.startswith("<"):          # base64 inside <STREAM>:
            closing = text.endswith("</STREAM>")       # astropy writes it as one
            data = text[:-len("</STREAM>")].strip() if closing else text   # huge line;
            lines += [data[i:i + 76] for i in range(0, len(data), 76)]     # wrap at 76
            lines += ["</STREAM>"] if closing else []                      # (RFC 2045)
        else:
            lines.append(text)
    out, in_group = [], False
    for text in lines:
        tag = text[1:].split(">")[0].split()[0] if text.startswith("<") else ""
        if tag in _DEPTH:
            depth = _DEPTH[tag]
            in_group = tag == "GROUP"
        elif in_group:
            depth = 1                      # inside a GROUP
        else:
            depth = 3                      # TD, or base64 text inside STREAM
        out.append(" " * (base + 2 * depth) + text)
    return "\n".join(out)


# ------------------------------------------------------------------ epoch images (07, 08)
EPOCH_IMAGE_URL = ("https://gea.esac.esa.int/data-server/data?ID=Gaia+DR4+{}"
                   "&RETRIEVAL_TYPE=EPOCH_IMAGE&LINKING_PARAMETER=SOURCE_ID")
CCDS = ["SM"] + [f"AF{i}" for i in range(1, 10)]     # order of the windows in a row


def get_epoch_images(source_id=None, path=None):
    """The EPOCH_IMAGE VOTable of a star: downloaded from DataLink and kept as
    epoch_image_<source_id>.xml in the current folder, or a file given by path."""
    if path:
        return path
    path = f"epoch_image_{source_id}.xml"
    url = EPOCH_IMAGE_URL.format(source_id)
    print("DataLink:", url)
    with urllib.request.urlopen(url, timeout=300) as r, open(path, "wb") as f:
        f.write(r.read())
    print("saved", path)
    return path


def read_epoch_images(path):
    """Cut an EPOCH_IMAGE VOTable into CCD windows.

    Returns (vot, transits). vot is the astropy VOTable table (PARAMs, FIELDs);
    transits is a list of (row, windows), sorted by transit_id (= time order:
    checked against g_obs_time of the epoch photometry). windows is a dict
    {"SM": image, "AF1": image, ...}, each image a float32 array of shape
    (along-scan samples, across-scan samples) in electrons.

    Each row holds the samples of all windows one after the other (sm_samples,
    then af19_samples); window k has n_samp_al[k] x n_samp_ac[k] samples, with
    the across-scan index running fastest. The arrays have a fixed length; a
    missing window (n_samp = 0, e.g. no AF9) leaves masked padding at the end.
    """
    import numpy as np
    from astropy.io.votable import parse_single_table

    vot = parse_single_table(path)
    t = vot.array
    transits = []
    for row in t[np.argsort(t["transit_id"])]:
        nal = np.asarray(row["n_samp_al"]).astype(int)
        nac = np.asarray(row["n_samp_ac"]).astype(int)
        samples = np.concatenate([np.ma.filled(np.ma.asarray(row[c], dtype="f4"), np.nan)
                                  for c in ("sm_samples", "af19_samples")])
        used = int(nal @ nac)
        if used > samples.size or not np.isnan(samples[used:]).all():
            print(f"transit {row['transit_id']}: windows need {used} of {samples.size} "
                  "samples, unexpected layout: skipped")
            continue
        windows, start = {}, 0
        for k, ccd in enumerate(CCDS):
            n = nal[k] * nac[k]
            if n:
                windows[ccd] = samples[start:start + n].reshape(nal[k], nac[k])
            start += n
        transits.append((row, windows))
    return vot, transits

