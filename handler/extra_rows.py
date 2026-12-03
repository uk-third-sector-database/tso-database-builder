'''Shared helpers for combining supplementary ("extra") rows.

Used by the CCEW and OSCR handlers, which previously each carried an
identical copy of this code. The only difference between the two copies was
the field used to decide which rows are candidates for merging
(CCEW: normalisedname, OSCR: uid), so that field is a required argument here.
'''
import pandas as pd


def clean(v):
    if v in ("", None) or pd.isna(v):
        return None
    return str(v).strip()


def is_compatible(r1, r2):
    """
    True if r1 and r2 can be merged without losing or overwriting info.
    (Shared keys must either match or one must be empty)
    """
    for k in sorted(set(r1) | set(r2)):
        v1 = clean(r1.get(k))
        v2 = clean(r2.get(k))

        if v1 is not None and v2 is not None and v1 != v2:
            return False
    return True


def merged_row(r1, r2):
    """
    Merge two compatible rows, preferring non-empty values.
    """
    merged = {}

    for k in sorted(set(r1) | set(r2)):
        v1 = clean(r1.get(k))
        v2 = clean(r2.get(k))

        merged[k] = v1 if v1 is not None else v2 if v2 is not None else ""

    return merged


def merge_extra_rows(new_extra_rows, extra_rows, key_field):
    """
    Merge extra_rows into new_extra_rows without losing data.
    Rows are merged if possible, otherwise kept as separate rows.
    Multiple rows per value of key_field are allowed.
    """

    # Work on a copy so we don't mutate external list
    result = list(new_extra_rows)

    for e in extra_rows:
        if not any(clean(v) for v in e.values()):
            continue

        key_value = e.get(key_field)
        if not key_value:
            # No key value -> just append
            result.append(e)
            continue

        placed = False

        for i, r in enumerate(result):
            if r.get(key_field) != key_value:
                continue

            if is_compatible(r, e):
                new_r = merged_row(r, e)

                result[i] = new_r
                placed = True
                break

        if not placed:
            result.append(e)

    return result
