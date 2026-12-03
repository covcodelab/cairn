import csv
import io

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from cairn.models import EntryStatus, PublicationRelease, RetentionRule
from cairn.publication import (
    PUBLIC_VIEWS,
    build_rows,
    render_csv,
    render_html,
    select_published,
    select_undecided,
    select_withheld,
)
from test_activities import _login, _user_id
from test_publication import _post

INTERNAL = "IG team disposal log SECRET-LOC"


@pytest.fixture
def pub(activities_client, activities_web_engine):
    return activities_client, activities_web_engine


def _rule(engine, label, *, status=EntryStatus.APPROVED, **kw) -> str:
    with Session(engine) as db:
        db.info["actor_id"] = _user_id(engine, "Ada Approver")
        rule = RetentionRule(
            label=label,
            period=kw.pop("period", "7 years"),
            trigger=kw.pop("trigger", "End of employment"),
            entry_status=status,
            **kw,
        )
        db.add(rule)
        db.commit()
        return rule.id


def rows_record(engine):
    with Session(engine) as db:
        return db.scalars(select(RetentionRule)).first()


def test_selection_excludes_proposed_and_rejected(pub):
    _, engine = pub
    _rule(engine, "beta")
    _rule(engine, "Alpha")
    _rule(engine, "Proposed", status=EntryStatus.PROPOSED)
    _rule(engine, "Rejected", status=EntryStatus.REJECTED)
    view = PUBLIC_VIEWS["retention"]
    with Session(engine) as db:
        assert [r.label for r in select_published(db, view)] == ["Alpha", "beta"]
        assert select_withheld(db, view) == []
        assert select_undecided(db, view) == []


def test_columns_and_internal_location_not_published(pub):
    _, engine = pub
    _rule(
        engine,
        "Staff files",
        legal_driver="Limitation Act",
        disposal_method="Shredding",
        disposal_record_location=INTERNAL,
    )
    _rule(engine, "Bare")
    view = PUBLIC_VIEWS["retention"]
    with Session(engine) as db:
        rows = build_rows(view, select_published(db, view))
    text = render_csv(view, rows)
    parsed = list(csv.reader(io.StringIO(text)))
    assert parsed[0] == [
        "Retention rule",
        "Period",
        "Starts from",
        "Legal basis for the period",
        "How it is disposed of",
    ]
    assert parsed[1] == ["Bare", "7 years", "End of employment", "", ""]
    assert parsed[2] == [
        "Staff files", "7 years", "End of employment", "Limitation Act", "Shredding",
    ]
    from datetime import date

    assert INTERNAL not in text + render_html(view, rows, date(2026, 12, 3))
    assert view.record_url(rows_record(engine)).startswith("/vocabularies/retention-rules/")
    assert view.title == "Retention schedule"
    assert view.filename_stem == "retention-schedule"


def test_preview_and_index_without_decisions(pub):
    client, engine = pub
    _rule(engine, "Staff files", disposal_record_location=INTERNAL)
    _login(client, engine, "Ada Approver")
    preview = client.get("/publication/retention").text
    assert "Staff files" in preview
    assert (
        "Every approved retention rule is published. "
        "There are no per-record decisions for this register."
    ) in preview
    assert "Records with no decision yet" not in preview
    assert "Publish selected" not in preview
    assert INTERNAL not in preview
    index = client.get("/publication").text
    assert index.count("Not applicable") == 2


def test_dpo_release_end_to_end(pub):
    client, engine = pub
    _rule(engine, "Staff files", disposal_record_location=INTERNAL)
    _rule(engine, "Proposed", status=EntryStatus.PROPOSED)
    _login(client, engine, "Ada Approver")
    response = _post(
        client, "/publication/retention/release", {"confirm": "yes"}, "/publication/retention"
    )
    assert response.status_code == 302
    with Session(engine) as db:
        release = db.scalars(select(PublicationRelease)).one()
        assert release.view_key == "retention"
        assert release.row_count == 1
        assert release.withheld_count == 0
        assert "Staff files" in release.csv and "Proposed" not in release.csv
        assert INTERNAL not in release.csv + release.html
        release_id = release.id
    download = client.get(f"/publication/releases/{release_id}/csv")
    assert "retention-schedule" in download.headers["content-disposition"]


def test_vocabulary_form_saves_disposal_record_location(pub):
    client, engine = pub
    rule_id = _rule(engine, "Staff files")
    _login(client, engine, "Ada Approver")
    page = f"/vocabularies/retention-rules/{rule_id}/edit"
    assert "Where disposal records are kept" in client.get(page).text
    response = _post(
        client,
        f"/vocabularies/retention-rules/{rule_id}",
        {
            "label": "Staff files",
            "period": "7 years",
            "trigger": "End of employment",
            "disposal_record_location": INTERNAL,
        },
        page,
    )
    assert response.status_code == 302
    with Session(engine) as db:
        assert db.get(RetentionRule, rule_id).disposal_record_location == INTERNAL
