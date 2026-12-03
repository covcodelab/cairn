import csv
import io
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from cairn.models import (
    AssetStatus,
    AuditEvent,
    BusinessFunction,
    EntryStatus,
    InformationAsset,
    LegalEntity,
    LegalEntityRoleType,
    PublicationDecision,
    PublicationRelease,
    RecordVersion,
    RetentionRule,
    SecurityClassification,
    SecurityMeasure,
    SecurityMeasureCategory,
    User,
    WithholdGround,
)
from cairn.publication import (
    PUBLIC_VIEWS,
    build_rows,
    changes,
    format_date,
    render_csv,
    render_html,
    select_published,
    select_undecided,
    select_withheld,
    validate_decision,
)
from cairn.templating import format_datetime, uk_local
from test_activities import _extract_csrf, _login, _user_id

SECRETS = {
    "custodian": "Zed Custodian Secret",
    "owner": "Olga Legacy Owner",
    "location": "Vault Basement Seven",
    "hosting_country": "Ruritania",
    "supplier": "Shadowy Hosting Ltd",
    "measure": "Quantum Vault Encryption",
    "notes": "Internal gossip about this asset",
}


def _make_asset(engine, label, *, decision="publish", environmental=False, **kw) -> str:
    with Session(engine) as db:
        db.info["actor_id"] = _user_id(engine, "Ada Approver")
        supplier = LegalEntity(label=SECRETS["supplier"], role_type=LegalEntityRoleType.PROCESSOR)
        measure = SecurityMeasure(
            label=SECRETS["measure"], category=SecurityMeasureCategory.TECHNICAL
        )
        function = db.scalars(select(BusinessFunction)).first()
        retention = RetentionRule(label="Seven years", period="7 years", trigger="end of year")
        db.add_all([supplier, measure, retention])
        db.flush()
        values = {
            "label": label,
            "description": "A plain description",
            "custodian": SECRETS["custodian"],
            "owner": SECRETS["owner"],
            "location": SECRETS["location"],
            "hosting_country": SECRETS["hosting_country"],
            "notes": SECRETS["notes"],
            "classification": SecurityClassification.OFFICIAL_SENSITIVE,
            "supplier_entity_id": supplier.id,
            "default_retention_id": retention.id,
            "iao_user_id": db.scalars(select(User)).first().id,
            "contains_personal_data": True,
            "publication_decision": PublicationDecision(decision),
            "holds_environmental_information": environmental,
        }
        if decision == "withhold":
            values["withhold_ground"] = WithholdGround.FOI_S31
            values["publication_note"] = "Because"
        values.update(kw)
        asset = InformationAsset(**values)
        asset.security_measures.append(measure)
        asset.business_functions.append(function)
        db.add(asset)
        db.commit()
        return asset.id


@pytest.fixture
def pub(activities_client, activities_web_engine):
    return activities_client, activities_web_engine


def _post(client, url, data=None, page="/publication"):
    token = _extract_csrf(client.get(page).text)
    return client.post(url, data={"csrf_token": token, **(data or {})})


def _token_from_detail(client, asset_id):
    return _extract_csrf(client.get(f"/assets/{asset_id}").text)


# --- validation -----------------------------------------------------------


def test_withhold_requires_ground_and_note():
    errors = validate_decision("withhold", "", "")
    assert {e["field"] for e in errors} == {"withhold_ground", "publication_note"}


def test_withhold_with_ground_and_note_is_valid():
    assert validate_decision("withhold", "foi_s31", "Public interest balance weighed") == []


def test_withhold_rejects_blank_note_and_unknown_ground():
    assert validate_decision("withhold", "foi_s31", "   ")[0]["field"] == "publication_note"
    assert validate_decision("withhold", "nonsense", "x")[0]["field"] == "withhold_ground"


def test_publish_and_undecided_need_nothing():
    assert validate_decision("publish", "", "") == []
    assert validate_decision("undecided", "", "") == []


def test_unknown_decision_rejected():
    assert validate_decision("maybe", "", "")[0]["field"] == "publication_decision"


# --- selection -----------------------------------------------------------


def test_iar_selection_excludes_unwanted(pub):
    _, engine = pub
    _make_asset(engine, "Published one")
    _make_asset(engine, "Undecided one", decision="undecided")
    _make_asset(engine, "Withheld one", decision="withhold")
    _make_asset(engine, "Proposed one", entry_status=EntryStatus.PROPOSED)
    _make_asset(engine, "Disposed one", status=AssetStatus.DISPOSED)
    view = PUBLIC_VIEWS["iar"]
    with Session(engine) as db:
        assert [a.label for a in select_published(db, view)] == ["Published one"]
        assert [a.label for a in select_withheld(db, view)] == ["Withheld one"]
        assert [a.label for a in select_undecided(db, view)] == ["Undecided one"]


def test_environmental_filter(pub):
    _, engine = pub
    _make_asset(engine, "Plain")
    _make_asset(engine, "Green", environmental=True)
    _make_asset(engine, "Green undecided", environmental=True, decision="undecided")
    _make_asset(engine, "Plain undecided", decision="undecided")
    view = PUBLIC_VIEWS["environmental"]
    with Session(engine) as db:
        assert [a.label for a in select_published(db, view)] == ["Green"]
        assert [a.label for a in select_undecided(db, view)] == ["Green undecided"]
        assert select_withheld(db, view) == []


# --- rendering -----------------------------------------------------------


def test_forbidden_values_never_appear(pub):
    _, engine = pub
    _make_asset(engine, "Safe asset")
    view = PUBLIC_VIEWS["iar"]
    with Session(engine) as db:
        rows = build_rows(view, select_published(db, view))
    out = render_csv(view, rows) + render_html(view, rows, date(2026, 12, 3))
    assert "Safe asset" in out
    assert "Seven years" in out
    for value in SECRETS.values():
        assert value not in out
    assert "Official sensitive" not in out
    assert "Official_sensitive" not in out


def test_csv_header_order_and_sorting(pub):
    _, engine = pub
    _make_asset(engine, "Zebra")
    _make_asset(engine, "Apple", environmental=True)
    view = PUBLIC_VIEWS["iar"]
    with Session(engine) as db:
        rows = build_rows(view, select_published(db, view))
    parsed = list(csv.reader(io.StringIO(render_csv(view, rows))))
    assert parsed[0] == [
        "Asset",
        "Type",
        "Description",
        "Business functions",
        "Holds personal data",
        "Holds environmental information",
        "Status",
        "Retention",
    ]
    assert [r[0] for r in parsed[1:]] == ["Apple", "Zebra"]
    assert parsed[1][4:6] == ["Yes", "Yes"]
    assert parsed[2][5] == "No"
    assert parsed[1][7] == "Seven years"


def test_html_structure_and_escaping(pub):
    _, engine = pub
    _make_asset(engine, "Scripty", description="<script>alert(1)</script>")
    view = PUBLIC_VIEWS["iar"]
    with Session(engine) as db:
        rows = build_rows(view, select_published(db, view))
    html = render_html(view, rows, date(2026, 12, 3))
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "<caption" in html
    assert '<th scope="col"' in html
    assert "<thead" in html
    assert "This information is available under the Open Government Licence v3.0." in html
    assert "Published on 3 December 2026" in html
    assert "1 row" in html
    assert "style" not in html.lower()


def test_changes_diff():
    previous = {"1": ["Alpha", "x"], "2": ["Beta", "y"], "3": ["Gamma", "z"]}
    current = {"1": ["Alpha", "x"], "2": ["Beta", "changed"], "4": ["Delta", "w"]}
    assert changes(previous, current) == {
        "added": ["Delta"],
        "removed": ["Gamma"],
        "changed": ["Beta"],
    }


def test_changes_with_no_previous():
    assert changes({}, {"1": ["Alpha"]}) == {"added": ["Alpha"], "removed": [], "changed": []}


# --- RBAC -----------------------------------------------------------


@pytest.mark.parametrize("who", ["Cody Contributor", "Vic Viewer"])
def test_contributor_and_viewer_forbidden(pub, who):
    client, engine = pub
    _login(client, engine, who)
    assert client.get("/publication").status_code == 403
    assert client.get("/publication/iar").status_code == 403


def test_curator_can_view_and_decide_but_not_release(pub):
    client, engine = pub
    asset_id = _make_asset(engine, "Needs deciding", decision="undecided")
    _make_asset(engine, "Already published")
    _login(client, engine, "Cara Curator")
    page = client.get("/publication/iar")
    assert page.status_code == 200
    assert "Needs deciding" in page.text
    assert "Approve release" not in page.text
    assert (
        _post(client, "/publication/iar/decide", {"record_id": [asset_id]}, "/publication/iar")
    ).status_code == 302
    response = _post(client, "/publication/iar/release", {"confirm": "yes"}, "/publication/iar")
    assert response.status_code == 403


def test_unknown_view_404(pub):
    client, engine = pub
    _login(client, engine, "Ada Approver")
    assert client.get("/publication/nope").status_code == 404


def test_index_lists_views(pub):
    client, engine = pub
    _make_asset(engine, "A")
    _make_asset(engine, "B", decision="undecided")
    _login(client, engine, "Ada Approver")
    page = client.get("/publication")
    assert page.status_code == 200
    assert "/publication/iar" in page.text
    assert "/publication/environmental" in page.text


# --- decide / release -----------------------------------------------------------


def test_bulk_decide_publishes_selected_with_audit(pub):
    client, engine = pub
    a = _make_asset(engine, "First", decision="undecided")
    b = _make_asset(engine, "Second", decision="undecided")
    c = _make_asset(engine, "Third", decision="undecided")
    _login(client, engine, "Cara Curator")
    response = _post(client, "/publication/iar/decide", {"record_id": [a, b]}, "/publication/iar")
    assert response.status_code == 302
    assert response.headers["location"] == "/publication/iar"
    with Session(engine) as db:
        decisions = {x.label: x.publication_decision for x in db.scalars(select(InformationAsset))}
        assert decisions["First"] == PublicationDecision.PUBLISH
        assert decisions["Second"] == PublicationDecision.PUBLISH
        assert decisions["Third"] == PublicationDecision.UNDECIDED
        events = db.scalars(
            select(AuditEvent).where(AuditEvent.event == "publication_decided")
        ).all()
        assert {e.entity_id for e in events} == {a, b}
        assert c not in {e.entity_id for e in events}


def test_bulk_decide_ignores_ids_outside_the_view(pub):
    client, engine = pub
    plain = _make_asset(engine, "Plain", decision="undecided")
    _login(client, engine, "Cara Curator")
    _post(client, "/publication/environmental/decide", {"record_id": [plain]}, "/publication/iar")
    with Session(engine) as db:
        assert db.get(InformationAsset, plain).publication_decision == PublicationDecision.UNDECIDED


def _release(client, key="iar", confirm=True):
    data = {"confirm": "yes"} if confirm else {}
    return _post(client, f"/publication/{key}/release", data, f"/publication/{key}")


def test_release_requires_confirmation(pub):
    client, engine = pub
    _make_asset(engine, "Pub")
    _login(client, engine, "Ada Approver")
    response = _release(client, confirm=False)
    assert response.status_code == 422
    assert "Confirm that you have checked these rows" in response.text
    with Session(engine) as db:
        assert db.scalars(select(PublicationRelease)).all() == []


def test_release_refused_with_zero_rows(pub):
    client, engine = pub
    _make_asset(engine, "Withheld", decision="withhold")
    _login(client, engine, "Ada Approver")
    response = _release(client)
    assert response.status_code == 422
    assert "nothing to publish" in response.text.lower()
    with Session(engine) as db:
        assert db.scalars(select(PublicationRelease)).all() == []


def test_two_releases_chain_and_record_changes(pub):
    client, engine = pub
    _make_asset(engine, "Alpha")
    _make_asset(engine, "Withheld", decision="withhold")
    _login(client, engine, "Ada Approver")
    first = _release(client)
    assert first.status_code == 302
    assert first.headers["location"] == "/publication"

    _make_asset(engine, "Beta")
    assert _release(client).status_code == 302
    with Session(engine) as db:
        releases = db.scalars(
            select(PublicationRelease).order_by(PublicationRelease.released_at)
        ).all()
        assert len(releases) == 2
        one, two = releases
        assert one.previous_release_id is None
        assert one.row_count == 1
        assert one.withheld_count == 1
        assert one.changes["added"] == ["Alpha"]
        assert two.previous_release_id == one.id
        assert two.row_count == 2
        assert two.changes["added"] == ["Beta"]
        assert two.changes["removed"] == []
        import hashlib

        assert two.sha256 == hashlib.sha256(two.csv.encode()).hexdigest()
        assert "Beta" in two.csv and "<caption" in two.html
        events = db.scalars(
            select(AuditEvent).where(AuditEvent.event == "publication_released")
        ).all()
        assert {e.entity_id for e in events} == {one.id, two.id}
        assert {e.entity_type for e in events} == {"publication_release"}


def test_preview_shows_changes_since_last_release(pub):
    client, engine = pub
    _make_asset(engine, "Alpha")
    _login(client, engine, "Ada Approver")
    _release(client)
    _make_asset(engine, "Beta")
    page = client.get("/publication/iar")
    assert "Added since the last release" in page.text
    assert "Beta" in page.text
    assert "I have checked these rows and they are safe to publish" in page.text


def test_downloads(pub):
    client, engine = pub
    _make_asset(engine, "Alpha")
    _login(client, engine, "Ada Approver")
    _release(client)
    with Session(engine) as db:
        release = db.scalars(select(PublicationRelease)).one()
        release_id = release.id
        stamp = uk_local(release.released_at).date().isoformat()
    csv_response = client.get(f"/publication/releases/{release_id}/csv")
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert (
        csv_response.headers["content-disposition"]
        == f'attachment; filename="information-asset-register-{stamp}.csv"'
    )
    assert "Alpha" in csv_response.text
    html_response = client.get(f"/publication/releases/{release_id}/html")
    assert html_response.headers["content-type"].startswith("text/html")
    assert html_response.headers["content-disposition"].startswith("attachment; filename=")
    assert html_response.headers["content-disposition"].endswith('.html"')
    assert client.get("/publication/releases/missing/csv").status_code == 404
    _login(client, engine, "Vic Viewer")
    assert client.get(f"/publication/releases/{release_id}/csv").status_code == 403


# --- asset decision UI -----------------------------------------------------------


def test_asset_page_shows_publication_section_to_curator(pub):
    client, engine = pub
    asset_id = _make_asset(engine, "Alpha", decision="undecided")
    _login(client, engine, "Cara Curator")
    page = client.get(f"/assets/{asset_id}")
    assert "Publication" in page.text
    assert f'action="/assets/{asset_id}/publication"' in page.text
    _login(client, engine, "Vic Viewer")
    page = client.get(f"/assets/{asset_id}")
    assert "Publication" in page.text
    assert f'action="/assets/{asset_id}/publication"' not in page.text


def test_asset_publication_post_forbidden_for_others(pub):
    client, engine = pub
    asset_id = _make_asset(engine, "Alpha", decision="undecided")
    _login(client, engine, "Cody Contributor")
    response = client.post(
        f"/assets/{asset_id}/publication",
        data={"csrf_token": "x", "publication_decision": "publish"},
    )
    assert response.status_code == 403


def test_asset_publication_post_requires_csrf(pub):
    client, engine = pub
    asset_id = _make_asset(engine, "Alpha", decision="undecided")
    _login(client, engine, "Cara Curator")
    response = client.post(
        f"/assets/{asset_id}/publication",
        data={"csrf_token": "bad", "publication_decision": "publish"},
    )
    assert response.status_code == 403


def test_asset_publication_withhold_validation_errors(pub):
    client, engine = pub
    asset_id = _make_asset(engine, "Alpha", decision="undecided")
    _login(client, engine, "Cara Curator")
    token = _token_from_detail(client, asset_id)
    response = client.post(
        f"/assets/{asset_id}/publication",
        data={
            "csrf_token": token,
            "publication_decision": "withhold",
            "withhold_ground": "",
            "publication_note": "",
        },
    )
    assert response.status_code == 422
    assert "There is a problem" in response.text
    with Session(engine) as db:
        assert db.get(InformationAsset, asset_id).publication_decision == (
            PublicationDecision.UNDECIDED
        )


def test_asset_publication_withhold_saved_audited_and_versioned(pub):
    client, engine = pub
    asset_id = _make_asset(engine, "Alpha", decision="undecided")
    _login(client, engine, "Cara Curator")
    token = _token_from_detail(client, asset_id)
    response = client.post(
        f"/assets/{asset_id}/publication",
        data={
            "csrf_token": token,
            "publication_decision": "withhold",
            "withhold_ground": "foi_s43",
            "publication_note": "Commercially sensitive; balance favours withholding",
        },
    )
    assert response.status_code == 302
    with Session(engine) as db:
        asset = db.get(InformationAsset, asset_id)
        assert asset.publication_decision == PublicationDecision.WITHHOLD
        assert asset.withhold_ground == WithholdGround.FOI_S43
        assert asset.version == 2
        event = db.scalars(
            select(AuditEvent).where(AuditEvent.event == "publication_decided")
        ).one()
        assert event.old_value["publication_decision"] == "undecided"
        assert event.new_value["publication_decision"] == "withhold"
        assert event.new_value["withhold_ground"] == "foi_s43"
        assert db.scalars(select(RecordVersion).where(RecordVersion.entity_id == asset_id)).all()
    page = client.get(f"/assets/{asset_id}")
    assert "Commercial interests (FOIA s43)" in page.text


def test_publish_clears_ground_keeps_note(pub):
    client, engine = pub
    asset_id = _make_asset(engine, "Alpha", decision="withhold")
    _login(client, engine, "Cara Curator")
    token = _token_from_detail(client, asset_id)
    client.post(
        f"/assets/{asset_id}/publication",
        data={
            "csrf_token": token,
            "publication_decision": "publish",
            "withhold_ground": "foi_s31",
            "publication_note": "Reviewed again",
        },
    )
    with Session(engine) as db:
        asset = db.get(InformationAsset, asset_id)
        assert asset.publication_decision == PublicationDecision.PUBLISH
        assert asset.withhold_ground is None
        assert asset.publication_note == "Reviewed again"


def test_environmental_flag_on_asset_form_and_detail(pub):
    client, engine = pub
    asset_id = _make_asset(engine, "Alpha", environmental=True)
    _login(client, engine, "Cara Curator")
    assert "Holds environmental information" in client.get(f"/assets/{asset_id}").text
    form = client.get(f"/assets/{asset_id}/edit").text
    assert "Environmental Information Regulations 2004, reg 2" in form


def test_publication_pages_have_no_inline_styles(pub):
    client, engine = pub
    _make_asset(engine, "Alpha", decision="undecided")
    _login(client, engine, "Ada Approver")
    for path in ("/publication", "/publication/iar"):
        assert 'style="' not in client.get(path).text


def test_review_page_links_publication(pub):
    client, engine = pub
    _login(client, engine, "Cara Curator")
    assert 'href="/publication"' in client.get("/review").text


def test_release_dates_use_govuk_format(pub):
    client, engine = pub
    _make_asset(engine, "Alpha")
    _login(client, engine, "Ada Approver")
    _release(client)
    with Session(engine) as s:
        released = s.scalars(select(PublicationRelease)).one().released_at
    long_date = format_date(released)
    iso = uk_local(released).date().isoformat()
    preview = client.get("/publication/iar").text
    assert f"Last released {long_date}." in preview
    assert iso not in preview
    index = client.get("/publication").text
    assert long_date in index
    assert iso not in index


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (datetime(2026, 12, 3, 0, 0, tzinfo=UTC), "3 December 2026 at midnight"),
        (datetime(2026, 12, 3, 0, 5, tzinfo=UTC), "3 December 2026 at 12:05am"),
        (datetime(2026, 12, 3, 9, 30, tzinfo=UTC), "3 December 2026 at 9:30am"),
        (datetime(2026, 12, 3, 12, 0, tzinfo=UTC), "3 December 2026 at midday"),
        (datetime(2026, 12, 3, 14, 5, tzinfo=UTC), "3 December 2026 at 2:05pm"),
        (datetime(2026, 7, 1, 23, 30, tzinfo=UTC), "2 July 2026 at 12:30am"),
        (datetime(2026, 7, 1, 13, 0), "1 July 2026 at 2:00pm"),
    ],
)
def test_format_datetime_is_uk_time_in_govuk_style(value, expected):
    assert format_datetime(value) == expected


def test_format_date_converts_datetimes_to_uk_date():
    assert format_date(datetime(2026, 7, 1, 23, 30, tzinfo=UTC)) == "2 July 2026"
    assert format_date(date(2026, 7, 1)) == "1 July 2026"
