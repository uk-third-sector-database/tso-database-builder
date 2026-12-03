#verify_build.py

import pandas as pd
from pandas._libs.parsers import STR_NA_VALUES


class RepresentationError(RuntimeError):
    """Raised when one or more build-input UIDs are absent from the outputs."""

    def __init__(self, missing_uids):
        self.missing_uids = frozenset(missing_uids)
        preview = ", ".join(sorted(self.missing_uids)[:10])
        suffix = (
            f" (first UIDs: {preview})"
            if preview
            else ""
        )
        super().__init__(
            f"{len(self.missing_uids):,} input organisation UID(s) are missing "
            f"from the spine and matches outputs{suffix}"
        )


def _nonblank_uids(values):
    """Return trimmed, non-null UID strings from a pandas Series."""

    return {
        value
        for value in values.dropna().astype(str).str.strip()
        if value
    }


def _input_uids(infiles):
    """Every UID in the build inputs, ignoring the two care registers."""

    infile_uids = set()
    for csvfile in infiles:
        # find all uids in infiles, excepting CIS and CQC
        df = pd.read_csv(csvfile, usecols=['uid','source'])
        # handlers emit lowercase source labels ('careinspectoratescot', 'carequalitycommission'),
        # so normalise case before filtering
        df = df[~df['source'].astype(str).str.lower().isin(['careinspectoratescot','carequalitycommission'])]
        uids = _nonblank_uids(df['uid'])
        infile_uids.update(uids)
        print(f'\tinfile {csvfile} has {len(uids)} (ignoring any CIS and CQC)')
    return infile_uids


def text_uid_column(values):
    """Prepare a text UID column (read with spine.release_io, where blanks
    are '' and nothing is missing) so it is treated exactly as the file-based
    check treats it: pandas' default reader regards strings such as 'NA' or
    'null' as missing, so they are dropped here too."""

    return values.where(~values.isin(STR_NA_VALUES))


def verify_representation_frames(infiles, output_uid_columns):
    """Check the build inputs against UID columns already held in memory.

    ``output_uid_columns`` is an iterable of pandas Series: the spine's uid
    column and the matches file's orgA_uid and orgB_uid columns.
    """

    infile_uids = _input_uids(infiles)

    print(f'\n\nTotal unique uids in all infiles = {len(infile_uids)} \n\n')

    spine_uids = set()
    for column in output_uid_columns:
        spine_uids.update(_nonblank_uids(column))

    print(f'\n\nUnique uids in spine and matches files = {len(spine_uids)}\n\n')

    # use set comprehension to find any expected from infiles which aren't in ofiles.
    print('All infile uids are expected in ofiles. Any missing?')
    diff = infile_uids.difference(spine_uids)
    print(f'Difference between infile and spine uid sets = {len(diff)}')
    print(sorted(diff))
    if diff:
        raise RepresentationError(diff)
    return diff


def _output_uid_columns(ofile_basename):
    """Lazily read the UID columns of the built spine and matches files."""

    for csv,fields in [(ofile_basename+'.spine.csv',['uid']),
                        (ofile_basename+'.matches.csv',['orgA_uid','orgB_uid'])]:
        df = pd.read_csv(csv,usecols=fields)
        for f in fields:
            yield df[f]


def verify_representation(infiles,ofile_basename):
    """File-based wrapper: reads the built spine and matches UID columns."""

    return verify_representation_frames(
        infiles, _output_uid_columns(str(ofile_basename)))
