"""Checks for the v1 fill rule (no data files; the frame is made up)."""
import pandas as pd

from build_study_set import FIELDS
from make_fills import join, make_fills, summarise

CA = "current_assets"


def frame() -> tuple[pd.DataFrame, pd.DataFrame]:
    # rows: high on blank PDF cell (fill) / review (no) / product has a value (no) / xbrl route (no)
    keys = {"coyno": ["00000001", "00000002", "00000003", "00000004"], "year_end_date": ["2020-03-31"] * 4}
    study = pd.DataFrame({"uid": [f"GB-COH-{c}" for c in keys["coyno"]], **keys,
                          "source_dataset": ["pdf_extraction"] * 3 + ["xbrl"],
                          "file_path": ["f"] * 4, "run_code": ["r"] * 4,
                          **{f"cur_{f}": [""] * 4 for f in FIELDS}})
    study.loc[2, f"cur_{CA}"] = "999"
    ext = pd.DataFrame({**keys, "layout": ["other"] * 4,
                        **{f: [""] * 4 for f in FIELDS}})
    ext[CA] = ["100", "200", "300", "400"]
    ext[f"{CA}_status"] = "parsed"
    ext[f"{CA}_confidence"] = ["high", "review", "high", "high"]
    ext[f"{CA}_raw"] = "Current assets 100"
    return study, ext


def test_only_high_confidence_blank_pdf_cells_are_filled():
    study, ext = frame()
    fills = make_fills(join(study, ext))
    assert fills[["coyno", "field", "value"]].values.tolist() == [["00000001", CA, "100"]]
    assert fills.loc[0, "status"] == "parsed" and fills.loc[0, "raw"] == "Current assets 100"
    s = summarise(join(study, ext)).set_index("field").loc[CA]
    assert s["n_pdf_rows"] == 3 and s["n_product_blank"] == 2 and s["n_fills"] == 1
    assert s["coverage_before"] == round(1 / 3, 4) and s["coverage_after"] == round(2 / 3, 4)


def test_extraction_must_cover_study_set_once():
    study, ext = frame()
    for bad in (ext.iloc[:3], pd.concat([ext, ext.iloc[:1]])):
        try:
            join(study, bad)
        except SystemExit:
            continue
        raise AssertionError("join should fail")
