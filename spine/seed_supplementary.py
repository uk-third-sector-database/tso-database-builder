'''Seed a freshly built supplementary file with a published release's rows.

A from-raw rebuild can only emit the historical name/address variants that
exist in its (partly bootstrapped) inputs, so it loses variant rows that
earlier pipeline runs accumulated from register snapshots which can no
longer be re-downloaded. The July 2026 trial rebuild produced 697,656
supplementary rows against published v1.0's 872,084 for this reason.

This step closes that gap: it unions the prior release's supplementary rows
into the freshly built file, keeping only rows whose organisation is still
represented in the freshly built release and skipping rows the rebuild
already has. "Represented" means the uid appears in the built spine OR in
any uid column of the built matches file: by convention an absorbed
organisation's supplementary rows keep the absorbed organisation's own uid,
with the matches file linking it to the surviving spine organisation (the
rebuilt supplementary itself contains ~124k such rows).
Seeded rows are placed directly after the organisation's existing block so
each uid's rows stay contiguous; organisations with no existing block are
appended at the end in uid order. The output is deterministic and the write
is atomic (temp file, then replace, with the pre-seed file kept as backup).

Run AFTER build-spine, BEFORE packaging a release:
    python cli.py seed-supplementary TSCS_spine.supplementary.csv \
        TSCS_spine.spine.csv TSCS_spine.matches.csv \
        <prior_release>/TSCS_spine.supplementary.csv
'''

import os

from spine.release_io import (
    frame_rows,
    read_csv_rows,  # noqa: F401 - re-exported; older callers import it from here
    read_matches,
    read_spine,
    read_supplementary,
    rows_frame,
    write_rows_to_temp,
)


def merge_supplementary_rows(base_header, base_rows, prior_header, prior_rows,
                             release_uids):
    '''Pure merge: returns (merged_rows, counts). Rows are lists; the uid is
    the first field. Prior rows are dropped when the organisation is absent
    from release_uids (the built spine's uids plus every uid in the built
    matches file) or when an identical row already exists (in the base file
    or already seeded).'''

    if prior_header != base_header:
        raise ValueError(
            'seed-supplementary: column mismatch between built file %s and '
            'prior release file %s - refusing to merge' % (base_header, prior_header))

    seen = {tuple(row) for row in base_rows}
    counts = {'base': len(base_rows), 'prior': len(prior_rows),
              'seeded': 0, 'duplicate': 0, 'org_not_in_release': 0}

    to_seed = {}  # uid -> rows, insertion-ordered
    for row in prior_rows:
        uid = row[0]
        if uid not in release_uids:
            counts['org_not_in_release'] += 1
            continue
        key = tuple(row)
        if key in seen:
            counts['duplicate'] += 1
            continue
        seen.add(key)
        to_seed.setdefault(uid, []).append(row)
        counts['seeded'] += 1

    last_index = {}
    for i, row in enumerate(base_rows):
        last_index[row[0]] = i

    merged = []
    for i, row in enumerate(base_rows):
        merged.append(row)
        uid = row[0]
        if last_index[uid] == i and uid in to_seed:
            merged.extend(to_seed.pop(uid))

    # organisations in the spine with prior-release history but no row in
    # the freshly built file: append their blocks in uid order
    for uid in sorted(to_seed):
        merged.extend(to_seed[uid])

    return merged, counts


def release_uid_universe_frames(spine_uids, matches):
    '''Every uid the built release knows: spine uids plus the uid, orgA_uid
    and orgB_uid columns of the matches table (absorbed organisations keep
    their own uid in the supplementary file, linked via matches).
    spine_uids is the spine's first column as text; matches is a text table.'''
    uids = set(spine_uids)
    for column in ('uid', 'orgA_uid', 'orgB_uid'):
        uids.update(matches[column])
    uids.discard('')
    return uids


def release_uid_universe(built_spine_csv, built_matches_csv):
    '''File-based wrapper around release_uid_universe_frames.'''
    spine_uids = read_spine(built_spine_csv, usecols=[0]).iloc[:, 0]
    matches = read_matches(built_matches_csv,
                           usecols=['uid', 'orgA_uid', 'orgB_uid'])
    return release_uid_universe_frames(spine_uids, matches)


def seed_supplementary_frames(built_supplementary, prior_supplementary,
                              release_uids):
    '''In-memory step: takes the built and prior supplementary text tables
    and the release's uid universe; returns (merged_table, counts).'''
    base_header, base_rows = frame_rows(built_supplementary)
    prior_header, prior_rows = frame_rows(prior_supplementary)
    merged, counts = merge_supplementary_rows(
        base_header, base_rows, prior_header, prior_rows, release_uids)
    return rows_frame(base_header, merged), counts


def write_seeded_supplementary(built_supplementary_csv, merged, counts):
    '''Atomically replaces the built supplementary file with the merged
    table, keeping the original as <name>.preseed.csv.'''
    header, rows = frame_rows(merged)

    backup = built_supplementary_csv.replace('.csv', '.preseed.csv')
    if os.path.exists(backup):
        raise RuntimeError(
            'seed-supplementary: backup %s already exists - this file appears '
            'to have been seeded already. Remove the backup to re-run.' % backup)

    tmp_path = write_rows_to_temp(built_supplementary_csv, header, rows)
    try:
        os.replace(built_supplementary_csv, backup)
        os.replace(tmp_path, built_supplementary_csv)
    except BaseException:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise

    print('seed-supplementary: %(base)s built rows + %(seeded)s seeded from the '
          'prior release (of %(prior)s prior rows: %(duplicate)s already present, '
          '%(org_not_in_release)s organisation no longer represented in the '
          'release).' % counts)
    print('seed-supplementary: wrote %s rows to %s (pre-seed file kept as %s)'
          % (len(rows), built_supplementary_csv, backup))


def seed_supplementary(built_supplementary_csv, built_spine_csv,
                       built_matches_csv, prior_supplementary_csv):
    '''Reads the four files, merges, and atomically replaces the built
    supplementary file, keeping the original as <name>.preseed.csv.'''

    release_uids = release_uid_universe(built_spine_csv, built_matches_csv)
    merged, counts = seed_supplementary_frames(
        read_supplementary(built_supplementary_csv),
        read_supplementary(prior_supplementary_csv),
        release_uids)
    write_seeded_supplementary(built_supplementary_csv, merged, counts)
    return counts
