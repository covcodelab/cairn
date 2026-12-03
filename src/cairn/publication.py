import csv
import hashlib
import io
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, object_session

from cairn.audit import record_event
from cairn.auth import get_csrf_token, require_role, verify_csrf
from cairn.db import get_session
from cairn.models import (
    DPIA,
    AssetStatus,
    BusinessFunction,
    EntryStatus,
    InformationAsset,
    ProcessingActivity,
    PublicationDecision,
    PublicationRelease,
    RecordStatus,
    Regime,
    RetentionRule,
    Role,
    ScreeningOutcome,
    User,
    WithholdGround,
    utcnow,
)
from cairn.regime import active_basis
from cairn.templating import templates

router = APIRouter()

require_publication_user = require_role(Role.CURATOR, Role.APPROVER_DPO)
require_releaser = require_role(Role.APPROVER_DPO)

OGL_STATEMENT = "This information is available under the Open Government Licence v3.0."
CONFIRM_LABEL = "I have checked these rows and they are safe to publish"

WITHHOLD_GROUND_LABELS = {
    WithholdGround.FOI_S24: "National security (FOIA s24)",
    WithholdGround.FOI_S31: "Law enforcement (FOIA s31)",
    WithholdGround.FOI_S38: "Health and safety (FOIA s38)",
    WithholdGround.FOI_S40: "Personal information (FOIA s40)",
    WithholdGround.FOI_S43: "Commercial interests (FOIA s43)",
    WithholdGround.EIR_12_5_A: (
        "International relations, defence, national security or public safety "
        "(EIR reg 12(5)(a))"
    ),
    WithholdGround.EIR_12_5_B: "The course of justice (EIR reg 12(5)(b))",
    WithholdGround.EIR_12_5_E: "Commercial confidentiality (EIR reg 12(5)(e))",
    WithholdGround.EIR_13: "Personal data (EIR reg 13)",
    WithholdGround.OTHER: "Other",
}

DECISION_LABELS = {
    PublicationDecision.UNDECIDED: "Not yet decided",
    PublicationDecision.PUBLISH: "Publish",
    PublicationDecision.WITHHOLD: "Withhold",
}


def validate_decision(decision: str, ground: str, note: str) -> list[dict]:
    try:
        PublicationDecision(decision)
    except ValueError:
        return [{"field": "publication_decision", "message": "Select a publication decision"}]
    if decision != PublicationDecision.WITHHOLD:
        return []
    errors = []
    try:
        WithholdGround(ground)
    except ValueError:
        errors.append({"field": "withhold_ground", "message": "Select the ground for withholding"})
    if not note.strip():
        errors.append(
            {"field": "publication_note", "message": "Enter why the ground applies"}
        )
    return errors


def decision_snapshot(entity) -> dict:
    return {
        "publication_decision": entity.publication_decision.value,
        "withhold_ground": entity.withhold_ground.value if entity.withhold_ground else None,
        "publication_note": entity.publication_note,
    }


def apply_decision(entity, decision: str, ground: str, note: str) -> None:
    entity.publication_decision = PublicationDecision(decision)
    entity.publication_note = note.strip() or None
    withholding = entity.publication_decision == PublicationDecision.WITHHOLD
    entity.withhold_ground = WithholdGround(ground) if withholding else None


def parse_decision_form(form) -> dict:
    return {
        "publication_decision": form.get("publication_decision", ""),
        "withhold_ground": form.get("withhold_ground", ""),
        "publication_note": form.get("publication_note", "").strip(),
    }


def save_decision(session: Session, user: User, entity, values: dict) -> None:
    old = decision_snapshot(entity)
    apply_decision(
        entity,
        values["publication_decision"],
        values["withhold_ground"],
        values["publication_note"],
    )
    session.flush()
    record_event(
        session,
        entity=entity,
        event="publication_decided",
        actor=user,
        old_value=old,
        new_value=decision_snapshot(entity),
    )


def publication_context(
    entity, values: dict | None = None, errors: list[dict] | None = None
) -> dict:
    errors = errors or []
    return {
        "decision_label": DECISION_LABELS[entity.publication_decision],
        "ground_label": (
            WITHHOLD_GROUND_LABELS[entity.withhold_ground] if entity.withhold_ground else ""
        ),
        "note": entity.publication_note or "",
        "values": values or decision_snapshot(entity) | {
            "withhold_ground": entity.withhold_ground.value if entity.withhold_ground else "",
            "publication_note": entity.publication_note or "",
        },
        "decision_options": [(d.value, label) for d, label in DECISION_LABELS.items()],
        "ground_options": [("", "Select a ground")]
        + [(g.value, label) for g, label in WITHHOLD_GROUND_LABELS.items()],
        "errors": errors,
        "error_map": {e["field"]: e["message"] for e in errors},
    }


DPIA_SUMMARY_MESSAGE = "Add a public summary before publishing this DPIA"


def dpia_publish_blocker(dpia: DPIA) -> str | None:
    return None if (dpia.public_summary or "").strip() else DPIA_SUMMARY_MESSAGE


def dpia_decision_errors(dpia: DPIA, values: dict) -> list[dict]:
    errors = validate_decision(
        values["publication_decision"], values["withhold_ground"], values["publication_note"]
    )
    if errors or values["publication_decision"] != PublicationDecision.PUBLISH:
        return errors
    blocker = dpia_publish_blocker(dpia)
    return [{"field": "publication_decision", "message": blocker}] if blocker else []


def _label(member) -> str:
    return member.value.replace("_", " ").capitalize()


def _yes_no(value: bool) -> str:
    return "Yes" if value else "No"


@dataclass(frozen=True)
class PublicView:
    key: str
    title: str
    filename_stem: str
    columns: list[tuple[str, Callable]]
    eligible: Callable[[Session], list]
    record_label: Callable
    record_url: Callable[..., str]
    publish_blocker: Callable[..., str | None] = lambda record: None
    uses_decisions: bool = True


def _eligible_assets(session: Session) -> list[InformationAsset]:
    return list(
        session.scalars(
            select(InformationAsset)
            .where(
                InformationAsset.entry_status == EntryStatus.APPROVED,
                InformationAsset.status != AssetStatus.DISPOSED,
            )
            .order_by(InformationAsset.label)
        )
    )


def _eligible_environmental(session: Session) -> list[InformationAsset]:
    return [a for a in _eligible_assets(session) if a.holds_environmental_information]


IAR_COLUMNS: list[tuple[str, Callable]] = [
    ("Asset", lambda a: a.label),
    ("Type", lambda a: _label(a.asset_type)),
    ("Description", lambda a: a.description or ""),
    ("Business functions", lambda a: "; ".join(sorted(f.label for f in a.business_functions))),
    ("Holds personal data", lambda a: _yes_no(a.contains_personal_data)),
    (
        "Holds environmental information",
        lambda a: _yes_no(a.holds_environmental_information),
    ),
    ("Status", lambda a: _label(a.status)),
    ("Retention", lambda a: a.default_retention.label if a.default_retention else ""),
]

def _asset_label(asset: InformationAsset) -> str:
    return asset.label


def _asset_url(asset: InformationAsset) -> str:
    return f"/assets/{asset.id}"


def _eligible_activities(session: Session) -> list[ProcessingActivity]:
    return list(
        session.scalars(
            select(ProcessingActivity)
            .where(ProcessingActivity.record_status == RecordStatus.ACTIVE)
            .order_by(ProcessingActivity.name)
        )
    )


def _eligible_dpias(session: Session) -> list[DPIA]:
    return list(
        session.scalars(
            select(DPIA)
            .join(ProcessingActivity, DPIA.activity_id == ProcessingActivity.id)
            .where(ProcessingActivity.record_status == RecordStatus.ACTIVE)
            .order_by(ProcessingActivity.name)
        )
    )


def _joined(values) -> str:
    return "; ".join(sorted(set(values)))


def _business_function_label(activity: ProcessingActivity) -> str:
    function = object_session(activity).get(BusinessFunction, activity.business_function_id)
    return function.label if function else ""


def _lawful_basis_label(activity: ProcessingActivity) -> str:
    record = active_basis(activity)
    if record is None:
        return ""
    basis = record.s35_basis if activity.regime == Regime.LAW_ENFORCEMENT else record.art6_basis
    return basis.label if basis else ""


REGISTER_COLUMNS: list[tuple[str, Callable]] = [
    ("Activity", lambda a: a.name),
    ("Business function", _business_function_label),
    ("Purpose", lambda a: a.purpose),
    ("People the data is about", lambda a: _joined(s.label for s in a.data_subjects)),
    (
        "Types of personal data",
        lambda a: _joined(link.category.label for link in a.data_category_links),
    ),
    ("Who we share it with", lambda a: _joined(r.label for r in a.recipients)),
    ("Lawful basis", _lawful_basis_label),
    (
        "How long we keep it",
        lambda a: _joined(f"{link.rule.label}: {link.rule.period}" for link in a.retention_links),
    ),
]

SCREENING_OUTCOME_PUBLIC_LABELS = {
    ScreeningOutcome.REQUIRED: "DPIA required",
    ScreeningOutcome.NOT_REQUIRED: "Not required",
    ScreeningOutcome.DOCUMENTED_NOT_REQUIRED: "Not required (reasons documented)",
}

DPIA_COLUMNS: list[tuple[str, Callable]] = [
    ("Activity", lambda d: d.activity.name),
    ("Screening outcome", lambda d: SCREENING_OUTCOME_PUBLIC_LABELS[d.screening_outcome]),
    ("Summary", lambda d: d.public_summary or ""),
    ("Review date", lambda d: format_date(d.review_date) if d.review_date else ""),
]

def _eligible_retention_rules(session: Session) -> list[RetentionRule]:
    return list(
        session.scalars(
            select(RetentionRule)
            .where(RetentionRule.entry_status == EntryStatus.APPROVED)
            .order_by(func.lower(RetentionRule.label))
        )
    )


RETENTION_COLUMNS: list[tuple[str, Callable]] = [
    ("Retention rule", lambda r: r.label),
    ("Period", lambda r: r.period),
    ("Starts from", lambda r: r.trigger),
    ("Legal basis for the period", lambda r: r.legal_driver or ""),
    ("How it is disposed of", lambda r: r.disposal_method or ""),
]

PUBLIC_VIEWS: dict[str, PublicView] = {
    "iar": PublicView(
        "iar",
        "Information asset register",
        "information-asset-register",
        IAR_COLUMNS,
        _eligible_assets,
        _asset_label,
        _asset_url,
    ),
    "environmental": PublicView(
        "environmental",
        "Environmental information register",
        "environmental-information-register",
        IAR_COLUMNS,
        _eligible_environmental,
        _asset_label,
        _asset_url,
    ),
    "register": PublicView(
        "register",
        "Register of processing activities",
        "register-of-processing-activities",
        REGISTER_COLUMNS,
        _eligible_activities,
        lambda a: a.name,
        lambda a: f"/activities/{a.id}",
    ),
    "dpia": PublicView(
        "dpia",
        "Data protection impact assessments",
        "data-protection-impact-assessments",
        DPIA_COLUMNS,
        _eligible_dpias,
        lambda d: f"{d.activity.name} DPIA",
        lambda d: f"/activities/{d.activity_id}",
        dpia_publish_blocker,
    ),
    "retention": PublicView(
        "retention",
        "Retention schedule",
        "retention-schedule",
        RETENTION_COLUMNS,
        _eligible_retention_rules,
        lambda r: r.label,
        lambda r: f"/vocabularies/retention-rules/{r.id}/edit",
        uses_decisions=False,
    ),
}


def _with_decision(session: Session, view: PublicView, decision: PublicationDecision):
    return [a for a in view.eligible(session) if a.publication_decision == decision]


def select_published(session: Session, view: PublicView) -> list[InformationAsset]:
    if not view.uses_decisions:
        return view.eligible(session)
    return _with_decision(session, view, PublicationDecision.PUBLISH)


def select_withheld(session: Session, view: PublicView) -> list[InformationAsset]:
    if not view.uses_decisions:
        return []
    return _with_decision(session, view, PublicationDecision.WITHHOLD)


def select_undecided(session: Session, view: PublicView) -> list[InformationAsset]:
    if not view.uses_decisions:
        return []
    return _with_decision(session, view, PublicationDecision.UNDECIDED)


def build_rows(view: PublicView, records: list) -> dict[str, list[str]]:
    rows = {r.id: [extract(r) for _, extract in view.columns] for r in records}
    return dict(sorted(rows.items(), key=lambda item: item[1][0].casefold()))


def render_csv(view: PublicView, rows: dict[str, list[str]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([label for label, _ in view.columns])
    writer.writerows(rows.values())
    return buffer.getvalue()


def format_date(value: date) -> str:
    return f"{value.day} {value:%B %Y}"


def render_html(view: PublicView, rows: dict[str, list[str]], published_on: date) -> str:
    title = escape(view.title)
    count = len(rows)
    head = "".join(f'<th scope="col">{escape(label)}</th>' for label, _ in view.columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>"
        for row in rows.values()
    )
    return (
        f"<h2>{title}</h2>\n"
        f"<p>Published on {format_date(published_on)}</p>\n"
        f"<p>{count} {'row' if count == 1 else 'rows'}</p>\n"
        f"<table>\n<caption>{title}</caption>\n"
        f"<thead><tr>{head}</tr></thead>\n<tbody>{body}</tbody>\n</table>\n"
        f"<p>{escape(OGL_STATEMENT)}</p>\n"
    )


def changes(previous: dict[str, list[str]], current: dict[str, list[str]]) -> dict:
    return {
        "added": sorted(current[i][0] for i in current.keys() - previous.keys()),
        "removed": sorted(previous[i][0] for i in previous.keys() - current.keys()),
        "changed": sorted(
            current[i][0] for i in current.keys() & previous.keys() if current[i] != previous[i]
        ),
    }


def _get_view(view_key: str) -> PublicView:
    view = PUBLIC_VIEWS.get(view_key)
    if view is None:
        raise HTTPException(status_code=404)
    return view


def _view_title(view_key: str) -> str:
    view = PUBLIC_VIEWS.get(view_key)
    return view.title if view else view_key


def _last_release(session: Session, view_key: str) -> PublicationRelease | None:
    return session.scalars(
        select(PublicationRelease)
        .where(PublicationRelease.view_key == view_key)
        .order_by(PublicationRelease.released_at.desc(), PublicationRelease.created_at.desc())
    ).first()


def _preview_context(
    request: Request, session: Session, user: User, view: PublicView, errors: list[dict]
) -> dict:
    published = select_published(session, view)
    rows = build_rows(view, published)
    last = _last_release(session, view.key)
    previous_rows = last.changes.get("snapshot", {}) if last else {}
    return {
        "user": user,
        "view": view,
        "headers": [label for label, _ in view.columns],
        "rows": list(rows.values()),
        "last_release": last,
        "changes": changes(previous_rows, rows),
        "withheld": select_withheld(session, view),
        "undecided": select_undecided(session, view),
        "can_release": user.role == Role.APPROVER_DPO,
        "confirm_label": CONFIRM_LABEL,
        "errors": errors,
        "csrf_token": get_csrf_token(request),
    }


@router.get("/publication")
def publication_index(
    request: Request,
    user: User = Depends(require_publication_user),
    session: Session = Depends(get_session),
):
    views = [
        {
            "view": view,
            "last": _last_release(session, view.key),
            "publish_count": len(select_published(session, view)),
            "withheld_count": len(select_withheld(session, view)),
            "undecided_count": len(select_undecided(session, view)),
        }
        for view in PUBLIC_VIEWS.values()
    ]
    releases = session.scalars(
        select(PublicationRelease).order_by(PublicationRelease.released_at.desc())
    ).all()
    history = [
        {"release": r, "title": _view_title(r.view_key)} for r in releases
    ]
    return templates.TemplateResponse(
        request,
        "publication/index.html",
        {"user": user, "views": views, "history": history},
    )


@router.get("/publication/releases/{release_id}/csv")
def download_release_csv(
    release_id: str,
    user: User = Depends(require_publication_user),
    session: Session = Depends(get_session),
):
    return _download(session, release_id, "csv", "text/csv; charset=utf-8")


@router.get("/publication/releases/{release_id}/html")
def download_release_html(
    release_id: str,
    user: User = Depends(require_publication_user),
    session: Session = Depends(get_session),
):
    return _download(session, release_id, "html", "text/html; charset=utf-8")


def _download(session: Session, release_id: str, kind: str, media_type: str) -> Response:
    release = session.get(PublicationRelease, release_id)
    if release is None:
        raise HTTPException(status_code=404)
    view = PUBLIC_VIEWS.get(release.view_key)
    stem = view.filename_stem if view else release.view_key
    filename = f"{stem}-{release.released_at.date().isoformat()}.{kind}"
    return Response(
        content=getattr(release, kind),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/publication/{view_key}")
def publication_preview(
    view_key: str,
    request: Request,
    user: User = Depends(require_publication_user),
    session: Session = Depends(get_session),
):
    view = _get_view(view_key)
    return templates.TemplateResponse(
        request, "publication/preview.html", _preview_context(request, session, user, view, [])
    )


@router.post("/publication/{view_key}/decide")
async def publication_decide(
    view_key: str,
    request: Request,
    user: User = Depends(require_publication_user),
    session: Session = Depends(get_session),
):
    view = _get_view(view_key)
    form = await request.form()
    verify_csrf(request, form.get("csrf_token"))
    selected = set(form.getlist("record_id"))
    for record in select_undecided(session, view):
        if record.id not in selected or view.publish_blocker(record):
            continue
        save_decision(
            session,
            user,
            record,
            {
                "publication_decision": "publish",
                "withhold_ground": "",
                "publication_note": record.publication_note or "",
            },
        )
    return RedirectResponse(f"/publication/{view.key}", status_code=302)


@router.post("/publication/{view_key}/release")
async def publication_release(
    view_key: str,
    request: Request,
    user: User = Depends(require_releaser),
    session: Session = Depends(get_session),
):
    view = _get_view(view_key)
    form = await request.form()
    verify_csrf(request, form.get("csrf_token"))
    errors = []
    if not form.get("confirm"):
        errors.append(
            {
                "field": "confirm",
                "message": "Confirm that you have checked these rows and they are safe to publish",
            }
        )
    rows = build_rows(view, select_published(session, view))
    if not rows:
        errors.append(
            {"field": "confirm", "message": "There is nothing to publish yet"}
        )
    if errors:
        return templates.TemplateResponse(
            request,
            "publication/preview.html",
            _preview_context(request, session, user, view, errors),
            status_code=422,
        )
    previous = _last_release(session, view.key)
    previous_rows = previous.changes.get("snapshot", {}) if previous else {}
    today = utcnow().date()
    csv_text = render_csv(view, rows)
    release = PublicationRelease(
        view_key=view.key,
        released_by=user.id,
        row_count=len(rows),
        withheld_count=len(select_withheld(session, view)),
        csv=csv_text,
        html=render_html(view, rows, today),
        sha256=hashlib.sha256(csv_text.encode()).hexdigest(),
        previous_release_id=previous.id if previous else None,
        changes={**changes(previous_rows, rows), "snapshot": rows},
    )
    session.add(release)
    session.flush()
    record_event(
        session,
        entity=release,
        event="publication_released",
        actor=user,
        new_value={
            "view_key": view.key,
            "row_count": release.row_count,
            "withheld_count": release.withheld_count,
            "sha256": release.sha256,
        },
    )
    return RedirectResponse("/publication", status_code=302)
