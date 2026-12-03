import csv
import io
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from cairn.models import (
    DPIA,
    AuditEvent,
    DataSubjectCategory,
    LawfulBasisRecord,
    PersonalDataCategory,
    ProcessingActivity,
    PublicationDecision,
    PublicationRelease,
    Recipient,
    RecipientType,
    RecordStatus,
    RecordVersion,
    Regime,
    RegimeScope,
    RetentionRule,
    ScreeningOutcome,
    WithholdGround,
)
from cairn.models.activity import ActivityDataCategory, ActivityRetention
from cairn.publication import (
    PUBLIC_VIEWS,
    build_rows,
    render_csv,
    render_html,
    select_published,
    select_undecided,
    select_withheld,
)
from conftest import art6, s35
from test_activities import _business_function_id, _login, _user_id
from test_publication import _post


@pytest.fixture
def pub(activities_client, activities_web_engine):
    return activities_client, activities_web_engine


SECRETS = {
    "owner": "Ada Approver",
    "description": "Confidential description text",
    "reference": "REF-SECRET-99",
    "risks": "Distinctive risk narrative",
    "mitigations": "Distinctive mitigation narrative",
    "dpo_advice": "Distinctive DPO advice",
    "necessity": "Distinctive necessity text",
    "notes": "Distinctive publication note",
}
SUMMARY = "A short public summary of the assessment"


def _make_activity(
    engine,
    name,
    *,
    decision="publish",
    status=RecordStatus.ACTIVE,
    regime=Regime.GENERAL,
    **kw,
) -> str:
    owner = _user_id(engine, "Ada Approver")
    with Session(engine) as db:
        db.info["actor_id"] = owner
        values = {
            "name": name,
            "reference": SECRETS["reference"],
            "description": SECRETS["description"],
            "business_function_id": _business_function_id(engine, "Prevention & Community Safety"),
            "purpose": "Keep people safe",
            "personal_data_source": ["from_data_subject"],
            "owner_id": owner,
            "next_review_at": date(2027, 1, 1),
            "record_status": status,
            "regime": regime,
            "publication_decision": PublicationDecision(decision),
        }
        if decision == "withhold":
            values["withhold_ground"] = WithholdGround.FOI_S31
            values["publication_note"] = SECRETS["notes"]
        values.update(kw)
        activity = ProcessingActivity(**values)
        db.add(activity)
        db.commit()
        return activity.id


def _decorate(engine, activity_id):
    with Session(engine) as db:
        db.info["actor_id"] = _user_id(engine, "Ada Approver")
        activity = db.get(ProcessingActivity, activity_id)
        activity.data_subjects.append(DataSubjectCategory(label="Residents"))
        activity.data_subjects.append(DataSubjectCategory(label="Carers"))
        activity.recipients.append(Recipient(label="Police", type=RecipientType.PUBLIC_BODY))
        category = PersonalDataCategory(label="Contact details")
        db.add(category)
        db.flush()
        activity.data_category_links.append(ActivityDataCategory(category=category))
        rule = RetentionRule(label="Seven years", period="7 years", trigger="Secret trigger")
        db.add(rule)
        db.flush()
        activity.retention_links.append(ActivityRetention(rule=rule))
        activity.basis_records.append(
            LawfulBasisRecord(regime_scope=RegimeScope.PART2, art6_basis=art6(db, "e"))
        )
        db.commit()


def _make_dpia(engine, activity_id, *, decision="publish", summary=SUMMARY, **kw) -> str:
    with Session(engine) as db:
        db.info["actor_id"] = _user_id(engine, "Ada Approver")
        dpia = DPIA(
            activity_id=activity_id,
            screening_outcome=ScreeningOutcome.REQUIRED,
            risks_to_individuals=SECRETS["risks"],
            mitigations=SECRETS["mitigations"],
            dpo_advice=SECRETS["dpo_advice"],
            necessity_proportionality=SECRETS["necessity"],
            public_summary=summary,
            review_date=date(2026, 12, 3),
            publication_decision=PublicationDecision(decision),
            **kw,
        )
        db.add(dpia)
        db.commit()
        return dpia.id


# --- selection -----------------------------------------------------------


def test_register_selection(pub):
    _, engine = pub
    _make_activity(engine, "Published")
    _make_activity(engine, "Undecided", decision="undecided")
    _make_activity(engine, "Withheld", decision="withhold")
    _make_activity(engine, "Draft", status=RecordStatus.DRAFT)
    _make_activity(engine, "Retired", status=RecordStatus.RETIRED)
    view = PUBLIC_VIEWS["register"]
    with Session(engine) as db:
        assert [a.name for a in select_published(db, view)] == ["Published"]
        assert [a.name for a in select_withheld(db, view)] == ["Withheld"]
        assert [a.name for a in select_undecided(db, view)] == ["Undecided"]


def test_dpia_selection(pub):
    _, engine = pub
    live = _make_activity(engine, "Live")
    draft = _make_activity(engine, "Draft", status=RecordStatus.DRAFT)
    _make_dpia(engine, live)
    _make_dpia(engine, live, decision="undecided")
    _make_dpia(engine, live, decision="withhold")
    _make_dpia(engine, draft)
    view = PUBLIC_VIEWS["dpia"]
    with Session(engine) as db:
        assert [view.record_label(d) for d in select_published(db, view)] == ["Live DPIA"]
        assert len(select_withheld(db, view)) == 1
        assert len(select_undecided(db, view)) == 1


# --- columns -----------------------------------------------------------


def _csv_rows(view, engine):
    with Session(engine) as db:
        rows = build_rows(view, select_published(db, view))
    return list(csv.reader(io.StringIO(render_csv(view, rows)))), rows


def test_register_columns(pub):
    _, engine = pub
    activity_id = _make_activity(engine, "Home visits")
    _decorate(engine, activity_id)
    parsed, _ = _csv_rows(PUBLIC_VIEWS["register"], engine)
    assert parsed[0] == [
        "Activity",
        "Business function",
        "Purpose",
        "People the data is about",
        "Types of personal data",
        "Who we share it with",
        "Lawful basis",
        "How long we keep it",
    ]
    name, function, purpose, subjects, data, recipients, basis, retention = parsed[1]
    assert name == "Home visits"
    assert function == "Prevention & Community Safety"
    assert purpose == "Keep people safe"
    assert subjects == "Carers; Residents"
    assert data == "Contact details"
    assert recipients == "Police"
    assert basis == "Public task"
    assert retention == "Seven years: 7 years"


def test_register_lawful_basis_law_enforcement(pub):
    _, engine = pub
    activity_id = _make_activity(engine, "Part 3", regime=Regime.LAW_ENFORCEMENT)
    with Session(engine) as db:
        db.info["actor_id"] = _user_id(engine, "Ada Approver")
        activity = db.get(ProcessingActivity, activity_id)
        activity.basis_records.append(
            LawfulBasisRecord(regime_scope=RegimeScope.PART2, art6_basis=art6(db, "e"))
        )
        activity.basis_records.append(
            LawfulBasisRecord(regime_scope=RegimeScope.PART3, s35_basis=s35(db, "s35_task"))
        )
        db.commit()
    parsed, _ = _csv_rows(PUBLIC_VIEWS["register"], engine)
    assert parsed[1][6].startswith("Based on law and necessary")


def test_register_lawful_basis_empty_without_record(pub):
    _, engine = pub
    _make_activity(engine, "No basis")
    parsed, _ = _csv_rows(PUBLIC_VIEWS["register"], engine)
    assert parsed[1][6] == ""


def test_dpia_columns(pub):
    _, engine = pub
    live = _make_activity(engine, "Live")
    _make_dpia(engine, live)
    parsed, _ = _csv_rows(PUBLIC_VIEWS["dpia"], engine)
    assert parsed[0] == ["Activity", "Screening outcome", "Summary", "Review date"]
    assert parsed[1] == ["Live", "DPIA required", SUMMARY, "3 December 2026"]


def test_forbidden_content_never_appears(pub):
    _, engine = pub
    activity_id = _make_activity(engine, "Safe activity")
    _decorate(engine, activity_id)
    _make_dpia(engine, activity_id)
    out = ""
    for key in ("register", "dpia"):
        view = PUBLIC_VIEWS[key]
        with Session(engine) as db:
            rows = build_rows(view, select_published(db, view))
        out += render_csv(view, rows) + render_html(view, rows, date(2026, 12, 3))
    assert "Safe activity" in out and SUMMARY in out
    for value in SECRETS.values():
        assert value not in out
    assert "Secret trigger" not in out


# --- DPIA summary rule -----------------------------------------------------------


def test_dpia_blocker():
    view = PUBLIC_VIEWS["dpia"]
    blank = DPIA(public_summary="  ")
    assert view.publish_blocker(blank) == "Add a public summary before publishing this DPIA"
    assert view.publish_blocker(DPIA(public_summary=SUMMARY)) is None
    assert PUBLIC_VIEWS["register"].publish_blocker(object()) is None


def test_dpia_publish_without_summary_is_422(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Live")
    dpia_id = _make_dpia(engine, activity_id, decision="undecided", summary=None)
    _login(client, engine, "Cara Curator")
    response = _post(
        client,
        f"/activities/{activity_id}/dpias/{dpia_id}/publication",
        {"publication_decision": "publish"},
        f"/activities/{activity_id}",
    )
    assert response.status_code == 422
    assert "Add a public summary before publishing this DPIA" in response.text
    with Session(engine) as db:
        assert db.get(DPIA, dpia_id).publication_decision == PublicationDecision.UNDECIDED


def test_bulk_decide_skips_dpia_without_summary_and_preview_explains(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Live")
    blocked = _make_dpia(engine, activity_id, decision="undecided", summary=None)
    ready = _make_dpia(engine, activity_id, decision="undecided")
    _login(client, engine, "Cara Curator")
    page = client.get("/publication/dpia")
    assert "Add a public summary before publishing this DPIA" in page.text
    assert f'value="{blocked}"' not in page.text
    assert f'value="{ready}"' in page.text
    _post(client, "/publication/dpia/decide", {"record_id": [blocked, ready]}, "/publication/dpia")
    with Session(engine) as db:
        assert db.get(DPIA, blocked).publication_decision == PublicationDecision.UNDECIDED
        assert db.get(DPIA, ready).publication_decision == PublicationDecision.PUBLISH


def test_dpia_form_has_public_summary_field(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Live")
    _login(client, engine, "Cara Curator")
    page = client.get(f"/activities/{activity_id}/dpias/new")
    assert "Public summary" in page.text
    assert "The ICO expects DPIAs to be published in full or as a summary" in page.text


def test_dpia_form_saves_public_summary(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Live")
    dpia_id = _make_dpia(engine, activity_id, summary=None)
    _login(client, engine, "Cara Curator")
    token = _post_token(client, f"/activities/{activity_id}/dpias/{dpia_id}/edit")
    response = client.post(
        f"/activities/{activity_id}/dpias/{dpia_id}/edit",
        data={
            "csrf_token": token,
            "screening_outcome": "required",
            "public_summary": SUMMARY,
        },
    )
    assert response.status_code == 302
    with Session(engine) as db:
        assert db.get(DPIA, dpia_id).public_summary == SUMMARY


def test_dpia_edit_cannot_clear_summary_while_publish(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Live")
    dpia_id = _make_dpia(engine, activity_id, decision="publish")
    _login(client, engine, "Cara Curator")
    token = _post_token(client, f"/activities/{activity_id}/dpias/{dpia_id}/edit")
    response = client.post(
        f"/activities/{activity_id}/dpias/{dpia_id}/edit",
        data={
            "csrf_token": token,
            "screening_outcome": "required",
            "public_summary": "   ",
        },
    )
    assert response.status_code == 422
    assert (
        "This DPIA is set to be published. "
        "Keep a public summary, or change its publication decision first" in response.text
    )
    with Session(engine) as db:
        assert db.get(DPIA, dpia_id).public_summary == SUMMARY


def _post_token(client, page):
    from test_activities import _extract_csrf

    return _extract_csrf(client.get(page).text)


# --- decision POSTs -----------------------------------------------------------


@pytest.mark.parametrize("who", ["Cody Contributor", "Vic Viewer"])
def test_activity_and_dpia_decisions_forbidden(pub, who):
    client, engine = pub
    activity_id = _make_activity(engine, "Live", decision="undecided")
    dpia_id = _make_dpia(engine, activity_id, decision="undecided")
    _login(client, engine, who)
    data = {"csrf_token": "x", "publication_decision": "publish"}
    assert client.post(f"/activities/{activity_id}/publication", data=data).status_code == 403
    url = f"/activities/{activity_id}/dpias/{dpia_id}/publication"
    assert client.post(url, data=data).status_code == 403


def test_activity_publication_section_visibility(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Live", decision="undecided")
    _login(client, engine, "Cara Curator")
    assert (
        f'action="/activities/{activity_id}/publication"'
        in client.get(f"/activities/{activity_id}").text
    )
    _login(client, engine, "Vic Viewer")
    page = client.get(f"/activities/{activity_id}")
    assert "Publication" in page.text
    assert f'action="/activities/{activity_id}/publication"' not in page.text


def test_activity_withhold_validation(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Live", decision="undecided")
    _login(client, engine, "Cara Curator")
    response = _post(
        client,
        f"/activities/{activity_id}/publication",
        {"publication_decision": "withhold"},
        f"/activities/{activity_id}",
    )
    assert response.status_code == 422
    assert "There is a problem" in response.text
    assert "Select the ground for withholding" in response.text


def test_activity_decision_audited_and_versioned(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Live", decision="undecided")
    _login(client, engine, "Cara Curator")
    response = _post(
        client,
        f"/activities/{activity_id}/publication",
        {
            "publication_decision": "withhold",
            "withhold_ground": "foi_s31",
            "publication_note": "Balance favours withholding",
        },
        f"/activities/{activity_id}",
    )
    assert response.status_code == 302
    with Session(engine) as db:
        activity = db.get(ProcessingActivity, activity_id)
        assert activity.publication_decision == PublicationDecision.WITHHOLD
        assert activity.withhold_ground == WithholdGround.FOI_S31
        assert activity.version == 2
        event = db.scalars(
            select(AuditEvent).where(AuditEvent.event == "publication_decided")
        ).one()
        assert event.entity_id == activity_id
        assert event.old_value["publication_decision"] == "undecided"
        assert event.new_value["publication_decision"] == "withhold"
        assert db.scalars(select(RecordVersion).where(RecordVersion.entity_id == activity_id)).all()


def test_dpia_decision_audited_and_versioned(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Live")
    dpia_id = _make_dpia(engine, activity_id, decision="undecided")
    _login(client, engine, "Cara Curator")
    page = client.get(f"/activities/{activity_id}").text
    assert f'action="/activities/{activity_id}/dpias/{dpia_id}/publication"' in page
    response = _post(
        client,
        f"/activities/{activity_id}/dpias/{dpia_id}/publication",
        {"publication_decision": "publish"},
        f"/activities/{activity_id}",
    )
    assert response.status_code == 302
    assert response.headers["location"] == f"/activities/{activity_id}"
    with Session(engine) as db:
        dpia = db.get(DPIA, dpia_id)
        assert dpia.publication_decision == PublicationDecision.PUBLISH
        assert dpia.version == 2
        event = db.scalars(
            select(AuditEvent).where(
                AuditEvent.event == "publication_decided", AuditEvent.entity_id == dpia_id
            )
        ).one()
        assert event.new_value["publication_decision"] == "publish"
        assert db.scalars(select(RecordVersion).where(RecordVersion.entity_id == dpia_id)).all()


def test_dpia_decision_for_wrong_activity_404(pub):
    client, engine = pub
    one = _make_activity(engine, "One")
    two = _make_activity(engine, "Two")
    dpia_id = _make_dpia(engine, one, decision="undecided")
    _login(client, engine, "Cara Curator")
    response = _post(
        client,
        f"/activities/{two}/dpias/{dpia_id}/publication",
        {"publication_decision": "publish"},
        f"/activities/{two}",
    )
    assert response.status_code == 404


# --- index and release -----------------------------------------------------------


def test_index_and_preview_list_all_views(pub):
    client, engine = pub
    _make_activity(engine, "Live", decision="undecided")
    _login(client, engine, "Ada Approver")
    page = client.get("/publication").text
    for key in ("iar", "environmental", "register", "dpia"):
        assert f"/publication/{key}" in page
        assert client.get(f"/publication/{key}").status_code == 200
    preview = client.get("/publication/register").text
    assert "Live" in preview and "/activities/" in preview


def test_register_release_end_to_end(pub):
    client, engine = pub
    activity_id = _make_activity(engine, "Home visits")
    _decorate(engine, activity_id)
    _make_activity(engine, "Not yet", decision="undecided")
    _login(client, engine, "Ada Approver")
    response = _post(
        client, "/publication/register/release", {"confirm": "yes"}, "/publication/register"
    )
    assert response.status_code == 302
    with Session(engine) as db:
        release = db.scalars(select(PublicationRelease)).one()
        assert release.view_key == "register"
        assert release.row_count == 1
        assert "Home visits" in release.csv
        assert "Not yet" not in release.csv
        assert SECRETS["description"] not in release.csv + release.html
        release_id = release.id
    download = client.get(f"/publication/releases/{release_id}/csv")
    assert "register-of-processing-activities" in download.headers["content-disposition"]
