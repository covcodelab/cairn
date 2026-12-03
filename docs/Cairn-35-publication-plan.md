# Cairn — Slice 35 Plan: Publication Releases

**Status:** v0.1. **Built 2026-12-03 (35a–35c on `feat/35-publication`), closing backlog item 35.** As built, the plan differs in four ways:
- The release `changes` JSON also stores the row snapshot keyed by record, so the next release can be compared with it.
- `PublicView` gained `record_label`, `record_url`, `publish_blocker` and `uses_decisions`.
- A DPIA already set to publish cannot have its public summary cleared.
- The withhold fields are always visible, because there is no GOV.UK conditional reveal in the codebase.
**Derives from:** backlog item 35, which comes from the ICO's definition document for joint authorities and boards (fire and rescue authorities), v4, 29 Oct 2021, read against the s46 FOIA records management code (2021) and EIR 2004 regs 2, 4, 5 and 7 (checked against the revised text). It follows the principle that exports are a separate mapping layer (Spec §10). Its decisions were made with John on 2026-12-03 (§7).
**What 35 delivers:** a way to publish Cairn's registers under the publication scheme without exposing what must not be published. Each publication is a **DPO-approved release**: an immutable, dated snapshot of a public view, produced as a CSV for re-use and an accessible HTML page for the website. Every record carries an explicit publish-or-withhold decision, and a record nobody has decided on is never published.

---

## 1. What a publication release is (and is not)

The backlog sketch was "public exports". Building it greenfield, the better design is a **release**:

- **A public view** is a fixed **allowlist** of columns over approved records, defined in code: label, type, description, business function, and so on. Security measures, locations, hosting country, classification, notes and named people are never in an allowlist.
- **A release** is one approved publication of one view. It stores the rendered CSV and HTML, the row and withheld counts, a hash, who approved it and when, and a link to the previous release of the same view. Releases are never edited. The release history is the record of "updated versions" that FOIA s19(2A) requires for a requested dataset.
- **Before approving, the DPO sees a preview.** It shows the exact rows to be published, the change since the last release (rows added, removed and changed), how many records are withheld, and which records have **no decision yet**. Undecided records are excluded and listed with a bulk "publish these" action.
- **The publish-or-withhold decision lives on the record.** A withhold records the ground relied on (an FOI exemption or EIR exception) and a note. Each decision is audited, and the versioning layer keeps prior values.

**Not in 35:**
- Cairn does not serve public pages. The web team publishes the HTML and CSV; Cairn stays off the public internet, as the complaints-intake decision did.
- No redaction of individual cells. A record is published whole, through the allowlist, or withheld.
- No scheduled or automatic releases. Every release is a person's decision.
- No FOI, EIR or SAR request casework (decided in backlog item 35).

---

## 2. Engineering design

### 2.1 The publication decision (`PublishableMixin`)

| Field | Type | Notes |
|---|---|---|
| `publication_decision` | enum `PublicationDecision` (`undecided` \| `publish` \| `withhold`) | Server default `undecided`, so existing rows backfill as undecided. |
| `withhold_ground` | enum `WithholdGround`, nullable | Required when `withhold`, cleared when `publish`. |
| `publication_note` | text, nullable | **Required when `withhold`**: why the ground applies and, for a qualified exemption, how the public interest balance came out. |

**`WithholdGround` values.** The grounds a fire and rescue register realistically needs. Headings were checked against the revised FOIA 2000 and EIR 2004 text on 2026-12-03:
- FOIA: s24 "National security", s31 "Law enforcement", s38 "Health and safety", s40 "Personal information", s43 "Commercial interests".
- EIR: reg 12(5)(a) "international relations, defence, national security or public safety", reg 12(5)(b) "the course of justice…", reg 12(5)(e) "the confidentiality of commercial or industrial information…", reg 13 "Personal data".
- `other`.

**Why the note is always required.** Under s2(3), s24, s31, s38 and s43 are qualified exemptions; s40(2) is absolute only where its first condition is met. Every EIR exception is subject to the reg 12(1)(b) public interest test, with a reg 12(2) presumption in favour of disclosure. So a withhold must evidence its reasoning, not just name a ground.

Applied to `InformationAsset` (35a), `ProcessingActivity` and `DPIA` (35b). Retention rules are published policy and carry no per-record decision (§2.4).

**Who decides:** curators and the DPO, on each record's detail page, through a "Publication" summary card with a small form. Every change writes a `publication_decided` audit event.

### 2.2 Public views (`src/cairn/publication.py`)

A `PublicView` is a key, a title, a filename stem, an allowlist of `(label, extract)` columns, and an `eligible(session)` query. The query returns approved, current records whose decision is `publish`, and separately reports the withheld and undecided ones. Ownership appears only as the business function (decided 2026-12-03).

| View key | Sub-slice | Records | Columns |
|---|---|---|---|
| `iar` | 35a | Approved assets not `disposed` | Asset; Type; Description; Business functions; Holds personal data; Holds environmental information; Status; Retention |
| `environmental` | 35a | The `iar` records where `holds_environmental_information` | Same as `iar`. This is the EIR reg 4 dissemination list. |
| `register` | 35b | `active` activities | Activity; Business function; Purpose; People the data is about; Types of personal data; Who we share it with; Lawful basis; How long we keep it |
| `dpia` | 35b | DPIAs set to publish, with a public summary | Activity; Screening outcome; Summary; Review date |
| `retention` | 35c | Approved retention rules | Retention rule; Period; Starts from; Legal basis for the period; How it is disposed of |

**New asset field (35a):** `holds_environmental_information`, a bool with server default false. Its hint quotes the reg 2(1) definition in plain English.
**New DPIA field (35b):** `public_summary`, text. Setting a DPIA to `publish` requires a non-empty summary, because the ICO accepts a summary in place of the full assessment.
**New retention-rule field (35c):** `disposal_record_location`, text, nullable: where the record of destruction is kept. It meets the evidence half of s46 code §2.3.1. Cairn does not hold the log itself.

### 2.3 Releases

**`PublicationRelease` table:**

| Field | Notes |
|---|---|
| `view_key` | Plain string, not an enum, so a new view needs no migration. |
| `released_at`, `released_by` | |
| `row_count`, `withheld_count` | |
| `csv`, `html` | The rendered outputs, stored. |
| `sha256` | Hash of the CSV. |
| `previous_release_id` | Nullable FK to this table. |
| `changes` | JSON: added, removed and changed row labels against the previous release. |

There is no update or delete route.

**Outputs:**
- **CSV:** a clean header row and data only, so it stays machine-readable, with a stable column order. The filename carries the view and release date. **Revised 2026-12-03:** the release date in the filename, in the HTML's "Published on" line and on Cairn's own pages is the UK date (Europe/London), not the UTC date in which `released_at` is stored. Cairn's pages show it in GOV.UK style: "3 December 2026", and in the release history "3 December 2026 at 2:05pm", using "midday" and "midnight".
- **HTML:** an accessible fragment for the website's CMS to style:
  - a heading, a "published on" date and a row count;
  - a table with a `<caption>` and `<th scope="col">`;
  - the Open Government Licence statement.

  It uses no styling and no scripts. Both outputs are served as downloads (`Content-Disposition: attachment`), so Cairn's CSP is unaffected.

**Routes.** All live under `/publication`, in the Review navigation section (curators and the DPO):

| Route | Purpose |
|---|---|
| `GET /publication` | Each view with its last release, its counts and its undecided count. The release history. |
| `GET /publication/{view}` | The preview: the rows to publish, the change since the last release, the withheld count, and the undecided list. |
| `POST /publication/{view}/decide` | Bulk "publish these" for selected undecided records. Curators and the DPO. Audited per record. |
| `POST /publication/{view}/release` | **DPO only.** Requires a confirmation checkbox. Writes the release and a `publication_released` audit event. |
| `GET /publication/releases/{id}/csv` and `/html` | Downloads. |

### 2.4 Why retention rules carry no decision

The retention schedule is policy (Class 5), not a list of holdings, and every approved rule should be public. If a rule ever needs withholding, the mixin can be added to it then, and the view's `eligible` query is the only other change.

### 2.5 Migrations

- **35a:**
  - creates the `publicationdecision` and `withholdground` enum types explicitly (`checkfirst=True`), because they precede `op.add_column`;
  - adds the three mixin columns and `holds_environmental_information` to `information_asset`;
  - creates `publication_release`.

  The downgrade drops the columns and the table, and leaves the enum types in place, following the `90c4514cc969` pattern.
- **35b:** adds the mixin columns to `processing_activity` and `dpia` using the existing enum types (`create_type=False`), plus `dpia.public_summary`.
- **35c:** adds `retention_rule.disposal_record_location`.

Each migration passes the `migrations-postgres` CI job: upgrade head, `alembic check`, and a round-trip of the newest revision.

---

## 3. Flow

```mermaid
flowchart LR
  R[Record approved] --> D{Publication decision}
  D -- undecided --> P[Preview lists it as needing a decision]
  D -- withhold + ground --> W[Counted as withheld, never published]
  D -- publish --> V[Public view allowlist]
  P -- bulk publish --> V
  V --> PR[Preview: rows, change since last release]
  PR -- DPO confirms --> REL[Immutable release: CSV + HTML]
  REL --> WEB[Web team publishes under the publication scheme]
```

---

## 4. What the ICO and the law ask, and where it lands

| Source | Expectation | Lands in |
|---|---|---|
| Definition document, Class 6 | "If you have prepared an information asset register, publish its contents" | `iar` view (35a) |
| Definition document, Class 3 | DPIAs "in full or summary format… as appropriate and relevant" | `dpia` view and `public_summary` (35b) |
| Definition document, Class 5 | "records retention, destruction and archive policies" | `retention` view (35c) |
| FOIA s19(2A); s45 code | A requested dataset is published "together with any updated versions" in a re-usable form; OGL recommended | Release history, CSV, OGL statement (35a) |
| EIR reg 4(1), 4(3) | Progressively make environmental information available electronically; excludes what reg 12 lets you refuse | `environmental` view; withhold grounds (35a) |
| s46 code §2.3.1 | Explain why information is no longer held, by a destruction record or policy | `retention` view and `disposal_record_location` (35c) |

---

## 5. Build sub-slices

| Sub-slice | Scope | Gate |
|---|---|---|
| **35a — Publication core and the IAR** | `PublishableMixin` and enums; the asset decision card; `holds_environmental_information`; `PublicationRelease`; `publication.py` with the `iar` and `environmental` views; the preview, bulk decide, release and downloads; navigation and RBAC; migration | Red/green TDD; pytest, ruff and PostgreSQL migrations; a live drive covering decide → preview → release → download |
| **35b — Register and DPIAs** | The mixin on activities and DPIAs; the decision cards; `public_summary`; the `register` and `dpia` views; migration | Same |
| **35c — Retention schedule and close-out** | The `retention` view; `disposal_record_location`; docs (§6); backlog item 35 marked done | Same |

---

## 6. Impact on existing documents

- **Field spec:** the new fields on Information Asset, Processing Activity, DPIA and Retention Rule; a new Publication Release record; §10 gains the public views beside the Art 30 and s61 mappings.
- **Integration Architecture:** the interface inventory gains the publication outputs (outbound, file-based, human-published).
- **Security Architecture:** the RBAC matrix gains publication decisions (curator, DPO) and release (DPO only).
- **Backlog:** item 35 marked done with a dated note and the suite count. Its "before building" questions were answered by John on 2026-12-03: business function only, no names.
- **CLAUDE.md:** the status paragraph mentions publication releases.

---

## 7. Decisions and open questions

**Decided 2026-12-03 (John):**
- Undecided records are excluded from a release, and listed in the preview with a bulk "publish these" action.
- Ownership appears as the business function only, never a named person.
- A release produces a CSV and an accessible HTML page. Cairn does not serve public pages.

**Resolved 2026-12-03:** the `WithholdGround` labels and citations were checked against the revised FOIA 2000 (ss2, 24, 31, 38, 40, 43) and EIR 2004 (regs 12, 13). The check led to the note being required on every withhold.

**Closed 2026-12-03 (John):** the P1 check on existing hand publication does not apply. Cairn has no live use yet, so there is no existing published IAR or DPIA page for a first release to replace.
