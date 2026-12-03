import os
import sys
from pathlib import Path

import click

from handler.base import do_csv_processing,compress_org_details,sort_csv_by_field

from handler.companies_house import CompaniesHouseDataHandler
from handler.co_ops import CoOpsDataHandler
from handler.careInspectScot import CareInspScotDataHandler
from handler.careQC import CQCDataHandler
from handler.socialHousingEng import SocialHousingEngDataHandler
from handler.ScotHousingReg import ScotHousingRegDataHandler
from handler.mutuals import MutualsDataHandler
from handler.ccew import CCEWDataHandler
from handler.ccni import CCNIDataHandler
from handler.oscr import OSCRDataHandler
from handler.preprocess_charity_regulators import process_ccew,process_ccni,process_oscr
from spine.bootstrap_base_files import write_base_files, AS_OF_ITERATION
from spine.bootstrap_ch_scrape import write_ch_scrape_bootstrap
from spine.bootstrap_lost_registers import write_lost_register_files
from spine.seed_supplementary import (
    release_uid_universe_frames,
    seed_supplementary as run_seed_supplementary,
    seed_supplementary_frames,
    write_seeded_supplementary,
)
from spine.suppress_echo_matches import (
    suppress_echo_frames,
    suppress_echo_matches as run_suppress_echo_matches,
    write_suppressed_matches,
)
from spine.build_public_spine import process_csvs_to_build_spine
from spine.verify_build import (
    RepresentationError,
    text_uid_column,
    verify_representation,
    verify_representation_frames,
)
from spine.add_cso_type import (
    add_cso_type_to_spine,
    classify_spine,
    write_classified_spine,
)
from spine.release import (
    MATCHES_FILENAME,
    SIC_FILENAME,
    SPINE_FILENAME,
    SUPPLEMENTARY_FILENAME,
    ReleasePackagingError,
    ReleaseValidationError,
    format_package_report,
    format_validation_report,
    prepare_release as run_prepare_release,
    validate_release as run_validate_release,
    validate_release_frames,
)
from spine.release_io import (
    read_matches,
    read_sic,
    read_spine_for_classification,
    read_supplementary,
    spine_as_published,
)
from spine.publish_filter import (
    apply_publish_filter,
    ensure_not_filtered,
    publish_filter as run_publish_filter,
    write_filtered_release,
)
from spine.source_alignment import (
    SourceAlignmentInputError,
    check_source_alignment_frames,
    format_report as format_alignment_report,
)


from handler.all_companies_house import main_process, sic_codes_lookup


# Add entries here of handler name to handler type for use by the command line
handler_map = {"CompaniesHouse": CompaniesHouseDataHandler,
               "CoOps": CoOpsDataHandler,
               "CareInspScot":CareInspScotDataHandler,
               "CQC":CQCDataHandler,
               "SocialHousingEng":SocialHousingEngDataHandler,
               "ScotHousingReg":ScotHousingRegDataHandler,
               "Mutuals":MutualsDataHandler,
               "CCEW":CCEWDataHandler,
               "OSCR":OSCRDataHandler,
               "CCNI":CCNIDataHandler}


@click.group()
def cli():
    ...


@cli.command()
@click.argument("source", type=click.Choice(handler_map.keys()))
@click.argument("infile")
@click.argument("outfile")
def process_source(source, infile, outfile):
    """
    Generate a SPINE format file using data pulled from a source
    """
    if 'CompaniesHouse' in source:
        # companies house data preprocessed to concatenate prior to creating spine and supplementary tables (in all_companies_house.py)
        compress_org_details(infile,outfile,CompaniesHouseDataHandler())
    else:
        do_csv_processing(infile, outfile, handler_map[source]())

    # create sorted csv file from spine.csv
    sort_csv_by_field(outfile,'removeddate', 'registerdate')


@cli.command()
@click.argument("charity_source", type=click.Choice(['ccew','oscr','ccni']))
def process_charity_source(charity_source):
    """
    Generate a SPINE format file using data pulled from a charity source
    """
    if charity_source == 'ccew':
        process_ccew()
    elif charity_source == 'oscr':
        process_oscr()
    elif charity_source == 'ccni':
        process_ccni()

@cli.command()
@click.argument("spine_csv")
@click.argument("supplementary_csv")
@click.argument("matches_csv")
@click.option("-o", "raw_data_root", default="../raw_data",
              help="Folder to write the reconstructed base files under (default ../raw_data).")
@click.option("--as-of", "as_of", default=AS_OF_ITERATION,
              help="Currency of the published release being read, as mm/yyyy "
                   "(default %s, the published v1.0 = January 2026 build)." % AS_OF_ITERATION)
def bootstrap_base_files(spine_csv, supplementary_csv, matches_csv, raw_data_root, as_of):
    """
    Reconstruct the three historical charity-regulator base files
    (ccew/ccew_spine_public.csv, oscr/oscr_spine_public.csv, ccni/ccni_spine.csv)
    from a published Spine release (its spine, supplementary and matches CSVs).
    Run this ONCE before process-charity-source when the original base files
    are unavailable - see RUNBOOK.md section 3.1.
    """
    write_base_files(spine_csv, supplementary_csv, matches_csv, raw_data_root, as_of=as_of)


@cli.command()
@click.argument("spine_csv")
@click.argument("supplementary_csv")
@click.argument("matches_csv")
@click.argument("sic_csv")
@click.option("-o", "raw_data_root", default="../raw_data",
              help="Folder to write the reconstructed scrape file under (default ../raw_data).")
def bootstrap_ch_scrape(spine_csv, supplementary_csv, matches_csv, sic_csv, raw_data_root):
    """
    Reconstruct the lost 2022 Companies House advanced-search scrape file
    (CompaniesHouse/ch_adv_scrape_bootstrap.csv) from a published Spine
    release (its spine, supplementary, matches and SIC_codes CSVs).
    Run this ONCE before preprocess-CH when the 2022 file is unavailable -
    without it a from-raw rebuild silently drops companies dissolved
    before the bulk downloads began. See RUNBOOK.md section 3.
    """
    write_ch_scrape_bootstrap(spine_csv, supplementary_csv, matches_csv,
                              sic_csv, raw_data_root)


@cli.command()
@click.argument("spine_csv")
@click.argument("supplementary_csv")
@click.argument("matches_csv")
@click.option("-o", "raw_data_root", default="../raw_data",
              help="Folder holding the register download folders (default ../raw_data).")
@click.option("--as-of", "as_of", default=AS_OF_ITERATION,
              help="Currency of the published release being read, as mm/yyyy "
                   "(default %s, the published v1.0 = January 2026 build)." % AS_OF_ITERATION)
def bootstrap_lost_registers(spine_csv, supplementary_csv, matches_csv,
                             raw_data_root, as_of):
    """
    Reconstruct the lost co-op / housing / care register history from a
    published Spine release: one historical snapshot file per register
    (Co-operatives, Social Housing England, Scottish Housing Regulator,
    Care Inspectorate Scotland) containing the organisations present in the
    release but absent from the fresh downloads on disk. Run ONCE, after the
    fresh register downloads are in place and BEFORE handler/preprocess.py -
    see RUNBOOK.md section 3.1.3. Refuses to overwrite its outputs.
    """
    write_lost_register_files(spine_csv, supplementary_csv, matches_csv,
                              raw_data_root, as_of=as_of)


@cli.command()
@click.argument("built_supplementary_csv")
@click.argument("built_spine_csv")
@click.argument("built_matches_csv")
@click.argument("prior_supplementary_csv")
def seed_supplementary(built_supplementary_csv, built_spine_csv,
                       built_matches_csv, prior_supplementary_csv):
    """
    Union a published release's supplementary rows into a freshly built
    supplementary file, so historical name/address variants that only exist
    in the published release are not lost by a from-raw rebuild. Keeps only
    rows whose organisation is represented in the freshly built release
    (spine uids plus matches uids - absorbed organisations keep their own
    uid in the supplementary file); skips rows the rebuild already produced.
    Run AFTER build-spine, before packaging. The pre-seed file is kept as
    <name>.preseed.csv.
    """
    run_seed_supplementary(built_supplementary_csv, built_spine_csv,
                           built_matches_csv, prior_supplementary_csv)


@cli.command()
@click.argument("built_matches_csv")
@click.argument("prior_matches_csv")
def suppress_echo_matches(built_matches_csv, prior_matches_csv):
    """
    Remove bootstrap-echo 'companyid - id_in_source' rows from a freshly
    built matches file: rows that re-fire on company numbers the bootstrap
    back-filled from the prior release's own links, restating an existing
    pair as if it were independent identifier evidence. A row is suppressed
    only if the prior release did not publish it, the prior release already
    linked the pair another way, and the pair keeps other evidence in the
    built file (so no pair is ever disconnected). Run AFTER build-spine.
    Keeps the original as <name>.preecho.csv and the removed rows as
    <name>.suppressed-echo.csv.
    """
    run_suppress_echo_matches(built_matches_csv, prior_matches_csv)


@cli.command()
@click.argument('ofile',default = 'CH.all.preprocess.csv',nargs=1)
def preprocess_CH(ofile):
    print(f'Running preprocess CH. ')
    main_process(ofile)
    print(f'file {ofile} written')


@cli.command()
@click.argument("infiles", nargs =-1)
@click.option("-o", "outfile_base", default="public_spine")
@click.option("--allow-missing-linkage", is_flag=True, default=False,
              help="Proceed even if the external linkage files (Find that Charity same-as, OSCR linkage) are missing. Without this flag a missing file stops the build, because those files supply the majority of cross-register links.")
def build_spine(infiles, outfile_base, allow_missing_linkage):
    """
    Generate organisational spine, plus matches, plus supplementary files, for all given inputs (in format {source}.spine.csv with {source}.supplementary.csv in the same folder)
    """
    MainOrgs = process_csvs_to_build_spine(infiles, allow_missing_linkage=allow_missing_linkage)
    print('PROGRESS: process_csvs_to_build_spine complete. Now to write to files...\n')
    print(MainOrgs)
    MainOrgs.write_out(outfile_base+'.spine.csv', 
                       outfile_base+'.supplementary.csv', 
                       outfile_base+'.matches.csv')
    


@cli.command()
@click.argument("infiles", nargs =-1)
@click.option("-o", "outfile_base", default="public_spine")
def check_spine(infiles, outfile_base):
    """Fail unless every non-care input UID is represented in the outputs."""

    if not infiles:
        raise click.ClickException("at least one source spine input is required")
    try:
        verify_representation(infiles, outfile_base)
    except RepresentationError as exc:
        raise click.ClickException(str(exc)) from exc
    

@cli.command()
@click.argument('ch_prepared_file')
@click.argument('spine_matches_file')
@click.argument('ofile')
def build_sic_codes_list(ch_prepared_file,spine_matches_file,ofile):
    sic_codes_lookup(ch_prepared_file,spine_matches_file,ofile)


@cli.command()
@click.argument('spine_csv')
@click.argument('sic_csv')
@click.option("-o", "outfile", default=None,
              help="Output path. If omitted the spine CSV is rewritten in place (as in the published release).")
@click.option("--matches", "matches_csv", default=None,
              help="The built matches CSV (which records are linked to each main record). "
                   "Default: <base>.matches.csv beside a spine named <base>.spine.csv.")
def add_cso_type(spine_csv, sic_csv, outfile, matches_csv):
    """
    Append the cso_type and cso_subtype classification columns to a built
    spine CSV, using the SIC codes lookup and the matches file (a main
    record is classified on the registers of every record linked to it).
    Must run after build-sic-codes-list.
    """
    try:
        add_cso_type_to_spine(spine_csv, sic_csv, outfile, matches_csv)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


def _write_console_report(path, text):
    """Save a report as the build script's `2>&1 | tee FILE` used to: the
    same text, encoding and line endings the console stream would carry."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    with open(path, "w", encoding=encoding, errors="replace") as handle:
        handle.write(text + "\n")


@cli.command("publish-filter")
@click.option("-o", "outfile_base", default="public_spine",
              help="Base name of the build outputs (as given to build-spine).")
def publish_filter_command(outfile_base):
    """
    Remove the records that are built but not published - dormant companies,
    property management companies and numbered shelf-company batches - from
    the spine, matches, supplementary and SIC files. Run LAST, after
    add-cso-type, seed-supplementary and suppress-echo-matches and before
    validate-release. The unfiltered files are kept as <name>.prefilter.csv
    and the removed main records are listed in <base>.excluded.csv (a review
    log that is never packaged).
    """
    try:
        run_publish_filter(outfile_base)
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc


@cli.command("post-build")
@click.argument("infiles", nargs=-1)
@click.option("-o", "outfile_base", default="public_spine",
              help="Base name of the build-spine outputs (as given to build-spine).")
@click.option("--ch-all", "ch_all_csv", required=True,
              help="Processed chronological CH.all.csv (for the SIC lookup and source alignment).")
@click.option("--prior-release-dir", required=True,
              help="Folder holding the prior release's TSCS_spine.supplementary.csv and TSCS_spine.matches.csv.")
@click.option("--ccew", "ccew_csv", required=True, help="Current CCEW register snapshot.")
@click.option("--oscr", "oscr_csv", required=True, help="Current OSCR register snapshot.")
@click.option("--ccni", "ccni_csv", required=True, help="Current CCNI register snapshot.")
@click.option("--ccni-encoding", default="latin-1", show_default=True)
@click.option("--validation-report", default=None,
              help="Where to save the release-validation report "
                   "(default: release-validation.txt beside the outputs).")
@click.option("--alignment-report", default=None,
              help="Where to save the source-alignment report "
                   "(default: source-alignment.txt beside the outputs).")
@click.option("--max-examples", default=10, show_default=True,
              help="Maximum example UIDs printed per failing source in the alignment report.")
@click.option("--validate-from-disk", is_flag=True, default=False,
              help="Run release validation by re-reading the four written files "
                   "(as validate-release does) instead of using the tables in memory.")
def post_build(infiles, outfile_base, ch_all_csv, prior_release_dir, ccew_csv,
               oscr_csv, ccni_csv, ccni_encoding, validation_report,
               alignment_report, max_examples, validate_from_disk):
    """
    Run every step that follows build-spine in one go: check-spine,
    build-sic-codes-list, add-cso-type, seed-supplementary,
    suppress-echo-matches, publish-filter, validate-release and the
    source-alignment check.

    Produces exactly the same files as running those commands one after
    another, but reads each large file once and passes the tables between
    the steps in memory instead of re-reading them from disk at every step.
    INFILES are the same source spine inputs given to build-spine.
    """
    if not infiles:
        raise click.ClickException("at least one source spine input is required")

    spine_csv = outfile_base + ".spine.csv"
    matches_csv = outfile_base + ".matches.csv"
    supplementary_csv = outfile_base + ".supplementary.csv"
    sic_csv = outfile_base + ".SIC_codes.csv"
    output_dir = Path(os.path.dirname(outfile_base) or ".")
    prior_supplementary_csv = os.path.join(prior_release_dir, SUPPLEMENTARY_FILENAME)
    prior_matches_csv = os.path.join(prior_release_dir, MATCHES_FILENAME)
    if validation_report is None:
        validation_report = str(output_dir / "release-validation.txt")
    if alignment_report is None:
        alignment_report = str(output_dir / "source-alignment.txt")

    try:
        ensure_not_filtered(outfile_base)   # before any file is rewritten
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo("post-build: loading the built spine and matches")
    spine = read_spine_for_classification(spine_csv)
    matches = read_matches(matches_csv)

    click.echo("post-build 1/8: verify every input UID is represented")
    try:
        verify_representation_frames(
            infiles,
            [spine["uid"],
             text_uid_column(matches["orgA_uid"]),
             text_uid_column(matches["orgB_uid"])])
    except RepresentationError as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo("post-build 2/8: build the SIC-code lookup")
    sic_codes_lookup(ch_all_csv, matches_csv, sic_csv)
    sic = read_sic(sic_csv)

    click.echo("post-build 3/8: add civil-society classifications")
    spine = classify_spine(spine, sic, matches)
    write_classified_spine(spine, spine_csv)
    # From here on the steps need the spine as its written file reads.
    spine = spine_as_published(spine, spine_csv)

    click.echo("post-build 4/8: carry forward historical supplementary values")
    release_uids = release_uid_universe_frames(spine.iloc[:, 0], matches)
    supplementary, counts = seed_supplementary_frames(
        read_supplementary(supplementary_csv),
        read_supplementary(prior_supplementary_csv),
        release_uids)
    del release_uids
    write_seeded_supplementary(supplementary_csv, supplementary, counts)

    click.echo("post-build 5/8: suppress bootstrap-echo match rows")
    matches, suppressed, counts = suppress_echo_frames(
        matches, read_matches(prior_matches_csv),
        matches_csv, prior_matches_csv)
    write_suppressed_matches(matches_csv, matches, suppressed, counts)
    del suppressed

    # The filter comes after every step that compares the build with the
    # prior release, so the *.prefilter.csv files it keeps are the complete
    # internal build, and before validation, so what is validated is exactly
    # what is published.
    click.echo("post-build 6/8: remove records that are not published")
    try:
        filtered = apply_publish_filter(spine, matches, supplementary, sic)
        write_filtered_release(outfile_base, filtered)
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc
    spine, matches = filtered.spine, filtered.matches
    supplementary, sic = filtered.supplementary, filtered.sic
    withheld_uids = filtered.withdrawn_uids
    del filtered

    click.echo("post-build 7/8: release validation")
    in_memory = (not validate_from_disk
                 and os.path.basename(spine_csv) == SPINE_FILENAME)
    try:
        if in_memory:
            result = validate_release_frames(output_dir, {
                SPINE_FILENAME: spine,
                MATCHES_FILENAME: matches,
                SUPPLEMENTARY_FILENAME: supplementary,
                SIC_FILENAME: sic,
            })
        else:
            result = run_validate_release(output_dir)
    except ReleaseValidationError as exc:
        _write_console_report(validation_report, "Error: %s" % exc)
        raise click.ClickException(str(exc)) from exc
    del supplementary, sic
    report_text = format_validation_report(result)
    _write_console_report(validation_report, report_text)
    click.echo(report_text)

    click.echo("post-build 8/8: population source-alignment validation")
    try:
        alignment = check_source_alignment_frames(
            spine_frame=spine,
            matches_frame=matches,
            spine=Path(spine_csv),
            matches=Path(matches_csv),
            ccew=Path(ccew_csv),
            oscr=Path(oscr_csv),
            ccni=Path(ccni_csv),
            companies_house=Path(ch_all_csv),
            ccni_encoding=ccni_encoding,
            withheld_uids=withheld_uids,
        )
    except SourceAlignmentInputError as exc:
        message = "Source-alignment input error: %s" % exc
        _write_console_report(alignment_report, message)
        click.echo(message, err=True)
        raise click.exceptions.Exit(2)
    report_text = format_alignment_report(alignment, max_examples=max_examples)
    _write_console_report(alignment_report, report_text)
    click.echo(report_text)
    if not alignment.passed:
        raise click.exceptions.Exit(1)


@cli.command("validate-release")
@click.argument(
    "data_dir",
    type=click.Path(
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        path_type=Path,
    ),
)
def validate_release_command(data_dir):
    """Validate the four canonical release CSV files in DATA_DIR.

    Checks file names, exact schemas, logical CSV rows, UIDs, dates, match
    references and SIC-code structure. Prints logical counts and SHA-256
    hashes. Any failed check exits nonzero.
    """
    try:
        result = run_validate_release(data_dir)
    except ReleaseValidationError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(format_validation_report(result))


@cli.command("prepare-release")
@click.argument(
    "data_dir",
    type=click.Path(
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        path_type=Path,
    ),
)
@click.argument(
    "guidance_html",
    type=click.Path(
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        path_type=Path,
    ),
)
@click.argument(
    "guidance_pdf",
    type=click.Path(
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        path_type=Path,
    ),
)
@click.argument(
    "licence_file",
    type=click.Path(
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        path_type=Path,
    ),
)
@click.argument(
    "output_dir",
    type=click.Path(
        exists=False,
        file_okay=False,
        dir_okay=True,
        writable=True,
        path_type=Path,
    ),
)
@click.option(
    "--zip/--no-zip",
    "create_zip",
    default=True,
    show_default=True,
    help="Also create a deterministic transport ZIP of the seven payload files.",
)
def prepare_release_command(
    data_dir,
    guidance_html,
    guidance_pdf,
    licence_file,
    output_dir,
    create_zip,
):
    """Validate and create a new, exact-whitelist public release directory.

    DATA_DIR supplies the four canonical TSCS CSVs. GUIDANCE_HTML,
    GUIDANCE_PDF and LICENCE_FILE must use their canonical published names.
    OUTPUT_DIR must not exist. This command only copies files; it never runs
    Git, commits, pushes or deploys.
    """
    try:
        result = run_prepare_release(
            data_dir,
            guidance_html,
            guidance_pdf,
            licence_file,
            output_dir,
            create_zip=create_zip,
        )
    except (ReleaseValidationError, ReleasePackagingError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(format_validation_report(result.validation))
    click.echo("")
    click.echo(format_package_report(result))


if __name__ == "__main__":
    cli()
