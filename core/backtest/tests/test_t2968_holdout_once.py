"""T-2968 (5 Nov 2026): a pre-registration's holdout is read once whatever the checkout or output folder.

Old code: each study hashed the raw bytes and kept the marker only in --out, so the Windows (CRLF) checkout of the
T-2954 pre-registration hashed to e5c9af97... while its holdout was marked under the LF digest a66a442c..., and a new
output folder held no marker at all: the holdout read as unspent."""
import json

import pytest

from backtest.core import holdout_once
from backtest.core.holdout_once import LedgerNotWritable, digest, marker

STUDIES = holdout_once.LEDGER.parent / "studies"


def test_crlf_and_lf_copies_have_one_digest(tmp_path):
    text = '{\n  "a": 1\n}\n'
    lf, crlf = tmp_path / "lf.json", tmp_path / "crlf.json"
    lf.write_bytes(text.encode())
    crlf.write_bytes(text.replace("\n", "\r\n").encode())
    assert digest(lf) == digest(crlf)


def test_a_spent_holdout_stays_spent_in_a_new_folder_and_any_checkout(tmp_path):
    prereg = tmp_path / "p.json"
    prereg.write_bytes(b'{\r\n  "trial": 1\r\n}\r\n')            # a Windows checkout
    ledger = tmp_path / "ledger.jsonl"
    first = marker(prereg, tmp_path / "run1", ledger)
    assert not first.exists()
    first.write_text(json.dumps({"variants": 3}), encoding="utf-8")
    linux = tmp_path / "p_lf.json"
    linux.write_bytes(prereg.read_bytes().replace(b"\r\n", b"\n"))
    assert marker(prereg, tmp_path / "run2", ledger).exists()     # old code: a new --out folder had no marker
    assert marker(linux, tmp_path / "run3", ledger).exists()      # old code: another checkout hashed differently
    row = json.loads(ledger.read_text(encoding="utf-8").splitlines()[0])
    assert row["digest"] == digest(prereg) and row["detail"] == {"variants": 3}


def test_the_holdouts_already_read_are_in_the_committed_ledger(tmp_path):
    for name in ("t2954_variant_search_preregistration.json", "t2882_gap_day_plan_preregistration.json",
                 "t2737_owner_pattern_preregistration.json", "t2736_preregistration.json",
                 "t2908_gift_gap_preregistration.json"):   # T-2908: read 7 Nov 2026
        assert marker(STUDIES / name, tmp_path / name).exists(), name
    (tmp_path / "never_read.json").write_text("{}", encoding="utf-8")
    assert not marker(tmp_path / "never_read.json", tmp_path / "other").exists()
    assert (holdout_once.Path(holdout_once.__file__).resolve().parents[1] / "holdout_spent.jsonl").is_file()


def test_t3189_the_ledger_goes_first_and_a_blocked_ledger_leaves_no_marker(tmp_path):
    prereg = tmp_path / "p.json"
    prereg.write_text('{"trial": 2}', encoding="utf-8")
    blocked = tmp_path / "ledger-is-a-folder"
    blocked.mkdir()
    spent = marker(prereg, tmp_path / "run", blocked)
    with pytest.raises(LedgerNotWritable, match="not spent"):
        spent.write_text("{}", encoding="utf-8")
    assert not spent.path.exists() and not spent.exists()    # old code: marker written, then the crash, then refused for good
    with pytest.raises(LedgerNotWritable):
        spent.ensure_writable()
    ledger = tmp_path / "ledger.jsonl"
    marker(prereg, tmp_path / "run", ledger).ensure_writable()
    assert ledger.read_text(encoding="utf-8") == ""          # checking writes no row
    marker(prereg, tmp_path / "run", ledger).write_text("{}", encoding="utf-8")
    assert marker(prereg, tmp_path / "run2", ledger).exists()


def test_t3503_an_edited_byte_or_a_renamed_copy_does_not_unspend_a_holdout(tmp_path):
    """Review 13 Nov 2026: the digest alone matched, so one edited byte of the pre-registration made its holdout readable
    again. Now the same file name, or the same study id under another name, is spent too."""
    ledger = tmp_path / "ledger.jsonl"
    prereg = tmp_path / "t9999_study_preregistration.json"
    prereg.write_text(json.dumps({"id": "T-9999 one holdout read", "holdout": ["2026-10-01", "2026-10-31"]}), encoding="utf-8")
    marker(prereg, tmp_path / "run1", ledger).write_text("{}", encoding="utf-8")
    assert json.loads(ledger.read_text(encoding="utf-8"))["study_id"] == "T-9999 one holdout read"
    prereg.write_text(json.dumps({"id": "T-9999 one holdout read", "holdout": ["2026-10-01", "2026-10-30"]}), encoding="utf-8")
    assert marker(prereg, tmp_path / "run2", ledger).exists()          # old code: a new digest read as unspent
    renamed = tmp_path / "t9999_study_v2_preregistration.json"
    renamed.write_text(json.dumps({"id": "T-9999 one holdout read", "note": "copy"}), encoding="utf-8")
    assert marker(renamed, tmp_path / "run3", ledger).exists()         # old code: another file, another digest
    other = tmp_path / "t9998_other_preregistration.json"
    other.write_text(json.dumps({"ticket": "T-9998"}), encoding="utf-8")
    assert not marker(other, tmp_path / "run4", ledger).exists()       # a different study is still unspent
    assert holdout_once.study_id(other) == "T-9998" and holdout_once.study_id(tmp_path / "missing.json") is None
