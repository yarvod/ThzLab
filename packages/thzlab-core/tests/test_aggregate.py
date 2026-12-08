import csv
import io
import json
from datetime import date

from thzlab_core.domain.aggregate import group_tables, single, to_csv, to_json, to_tsv
from thzlab_core.domain.markdown import Table
from thzlab_core.domain.query import TableRef


def ref(entry_id, day, columns, units, rows, title="IV"):
    return TableRef(
        entry_id, f"title {entry_id}", day, 0, Table(title, columns, units, rows)
    )


IV_1 = ref("e1", date(2026, 11, 3), ("Vb", "I"), ("mV", "uA"), (("0,5", "0,1"),))
IV_2 = ref("e2", date(2026, 11, 4), ("vb", "I "), ("mV", "uA"), (("2,8", "⟦?41⟧"),))
OTHER = ref("e3", date(2026, 11, 5), ("T",), ("K",), (("4.2",),), title="Cooling")


def test_tables_with_the_same_columns_and_units_become_one_group():
    groups = group_tables([IV_1, OTHER, IV_2])

    assert [g.sources for g in groups] == [(IV_1, IV_2), (OTHER,)]
    assert groups[0].title == "IV"
    assert groups[0].header() == ("entry", "date", "Vb, mV", "I, uA")
    assert groups[0].rows() == (
        ("e1", "2026-11-03", 0.5, 0.1),
        ("e2", "2026-11-04", 2.8, 41.0),
    )
    assert groups[0].sources_of_rows() == (IV_1, IV_2)


def test_a_group_is_written_as_csv_tsv_and_json():
    group = single(OTHER)

    rows = list(csv.reader(io.StringIO(to_csv(group))))
    assert rows == [["entry", "date", "T, K"], ["e3", "2026-11-05", "4.2"]]
    assert to_tsv(group) == "entry\tdate\tT, K\ne3\t2026-11-05\t4.2\n"
    assert json.loads(to_json(group)) == {
        "title": "Cooling",
        "columns": ["entry", "date", "T, K"],
        "rows": [["e3", "2026-11-05", 4.2]],
    }
