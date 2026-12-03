# Cairn — DPIA for Cairn's own processing

**Status:** draft v0.1, 2026-12-03, for DPO review. Closes backlog item 6 once the DPO signs it off. This is Cairn's assessment of **its own** processing of personal data, not a DPIA held in Cairn's DPIA register.
**Structure:** this follows the ICO DPIA template, and covers the minimum contents of UK GDPR Art 35(7)(a)–(d). Those were checked against the revised text on 2026-12-03: DUAA changed only the regulator's name in Art 35(4)–(5).
**Sources:** the code at `main` 4c5178b, Security Architecture v0.1, NFRs v0.1 §5 (retention) and §6 (logs), Solution Architecture v0.1, and the slice 35 plan.

---

## 1. Need for a DPIA (screening)

Cairn records *how* the organisation processes personal data. It does not ingest the data it documents (Integration Architecture: no live data feeds). Its own processing is mostly about staff: who signed in, who wrote and approved what, and who owns an asset. Several features add smaller amounts of other personal data:
- intake respondents' contact details and free-text answers;
- free-text notes on complaints;
- publication withhold notes.

**Screening view (for the DPO to confirm):** none of the Art 35(3) cases applies, and no item on the Commission's list of processing likely to be high risk does either. A DPIA is therefore **not mandatory**. The project committed to one anyway (Project Plan §10, cross-cutting workstreams; §6 makes it a Phase 3 deliverable), and it is good practice because:
- the data subjects include members of the public, through complaints;
- free text can carry special category data;
- the audit design deliberately keeps history.

The original scoping predates SSO, intake and publication; §7 lists what changed.

---

## 2. Description of the processing (Art 35(7)(a))

### 2.1 Purposes

1. **Accountability records.** Keep the organisation's ROPA (Art 30), information asset register and linked registers, and show who made each entry and who approved it (Art 5(2)).
2. **Access control and security.** Authenticate staff through the organisation's identity provider, enforce roles, and keep an audit trail of sign-ins, denials and changes (Art 32).
3. **Information audit (intake).** Collect answers from staff about their processing and assets, and follow up the gaps.
4. **Statutory complaints.** Track data protection complaints (DPA 2018 s164A, as inserted by DUAA). *Breach records (Art 33(5)) are modelled (`BreachRecord`), but no screen reads or writes them, so Cairn holds no breach data today. See A7.*
5. **Publication.** Decide what is published under the FOIA publication scheme and EIR reg 4, and why anything is withheld.

### 2.2 Personal data held

| Data | Data subjects | Where in Cairn | Notes |
|---|---|---|---|
| Display name, work email, role, business function, active flag | Staff users | `User` | Email is matched to the IdP on first login |
| IdP subject identifier | Staff users | `User.oidc_subject`; the security log for refused sign-ins | Pseudonymous, but personal data |
| Session cookie: user id, sign-in time, logout hint | Staff users | Signed cookie, not stored server-side | 12h absolute, 60m idle |
| Who did what, and when | Staff users | `AuditEvent`, `RecordVersion`, and every record's `created_by` / `updated_by` | Append-only by design (Security Architecture §4) |
| Activity owner, asset IAO | Staff users | `ProcessingActivity.owner_id`, `InformationAsset.iao_user_id` | Never published (slice 35 allowlists) |
| Asset owner and custodian as free text | Staff, and possibly supplier staff | `InformationAsset.owner`, `.custodian` | Intake can raise a gap to bind a named owner to a user account |
| Supplier contact | Supplier staff | `LegalEntity.contact` | Usually a role mailbox. Could be a named person |
| Respondent and follow-up contact | Staff | `IntakeSubmission.respondent_id`, `.respondent_contact` | Shown to curators in the gaps queue |
| Intake answers (free text) | Staff, and anyone they mention | `IntakeSubmission.answers` | May incidentally contain personal or special category data |
| Questionnaire CSV import rows | As intake | `ImportBatch.rows` | The raw uploaded rows are kept |
| Complaint notes and progress | **Members of the public** (complainants), and staff | `ComplaintRecord.enquiries_note`, `.progress_updates` | The record has **no complainant identity fields**; identity appears only where staff type it into free text |
| Breach summary | People affected by a breach, and staff | `BreachRecord.summary` | **Modelled, not built:** no route or form uses it, so nothing is held. Free text, and could hold special category data once built (A7) |
| Publication withhold note | Anyone named in the reasoning | `publication_note` on assets, activities and DPIAs | Required on every withhold; never published |
| Other free-text notes on records | Anyone mentioned | Descriptions, notes, `change_note`, gap resolution notes | Incidental |

**Not held:** passwords (SSO only), payment data, the documented processing's own data, and personal data in application logs (NFR §6), apart from the IdP subject of a refused sign-in.

### 2.3 Scope and context

- **Volume:** tens of staff users (NFR sizing). Complaints are low in number: a few a year for a fire and rescue service.
- **Access:** staff only, through SSO with MFA at the IdP. There are four roles, deny-by-default (Security Architecture §3). A contributor sees only their own function's drafts and their own intake.
- **Hosting:** a single-tenant container and PostgreSQL in the organisation's estate. The reference deployment is a UK cloud region. There are no international transfers.
- **Processors:** the hosting provider, and Microsoft for Entra ID. Both are existing estate processors under existing contracts. Cairn adds no new processor. Item 15 (notification emails) will add the estate's mail relay; reassess it then.
- **Outputs:** Art 30 exports (internal) and publication releases. Releases carry business functions only, never names (slice 35 decision, 2026-12-03).

---

## 3. Consultation (Art 35(9))

Art 35(9) asks the controller to seek data subjects' views "where appropriate".
- **Staff** are the main data subjects. They are reached through the pilot comms pack (`Cairn-pilot-comms-pack.md`), which should say what Cairn records about respondents, and through the pilot retrospective (P5).
- **Complainants** are not consulted directly, which is proportionate given the minimal fields. The complaints privacy notice should mention Cairn.
- **Internal:** the DPO, SIRO, IT security (the pen test in Phase 3) and HR (staff data).

**Action:** add a short "what Cairn records about you" paragraph to the pilot comms pack (A5).

---

## 4. Necessity and proportionality (Art 35(7)(b))

### 4.1 Lawful basis (for the DPO to confirm)

| Purpose | Art 6 basis | Why |
|---|---|---|
| Accountability records, attribution | 6(1)(c) legal obligation | Art 30 and Art 5(2). Named attribution is what makes the record evidence |
| Access control and audit | 6(1)(c) | Art 32 security of processing |
| Intake | 6(1)(e) public task, or 6(1)(c) | Gathering the information needed to meet Art 30 |
| Complaints | 6(1)(c) | DPA 2018 s164A duty to facilitate complaints |
| Breach records *(when built, A7)* | 6(1)(c) | Art 33(5) duty to document breaches |
| Publication decisions | 6(1)(c) | FOIA s19 publication scheme, EIR reg 4 |

Legitimate interests is not used. As a public authority, the organisation cannot rely on it for its tasks (Art 6(1), final subparagraph).

### 4.2 Special category and criminal offence data

Cairn has no special category field. Special category data can still arrive in free text: a complaint note mentioning a disability, or an intake answer describing health data. A breach summary would be the same once the breach module is built. **Options for the DPO:**
- (a) **Rely on DPA 2018 Sch 1 para 6** (statutory purposes): necessary for a function conferred by an enactment (s164A, and Art 33(5) once breaches are recorded) and for reasons of substantial public interest. It needs an appropriate policy document (Sch 1 para 5(1)). The organisation probably already has one that could be extended to cover Cairn.
- (b) **Treat it as data to keep out:** guidance in Cairn's hint text tells staff not to put health or other special category details in notes, so any that appears is removed when found.

**Recommendation:** do both. Guidance minimises the data, and the existing APD covers what slips through.

### 4.3 Minimisation, accuracy, rights

- **Minimisation:**
  - Complaint records hold no complainant identity fields.
  - Publication is a column allowlist, so names never reach a release.
  - Logs carry no personal data.
  - The respondent contact field is optional.
- **Accuracy:** user details come from the IdP; display name and email are kept current by the DPO in user admin.
- **Rights:** staff and complainants can make a subject access request. Free text can only be searched with a database query, because Cairn has no cross-record search screen (**action A3**). The right to erasure is limited where the processing is a legal obligation (Art 17(3)(b)), but **storage limitation (Art 5(1)(e)) still applies**; see §5, risk R1.

---

## 5. Risks (Art 35(7)(c))

Likelihood and severity are rated low, medium or high, as the ICO template does.

| # | Risk | Likelihood | Severity | Overall |
|---|---|---|---|---|
| R1 | **Personal data kept longer than necessary.** Nothing in Cairn deletes or redacts personal data. NFR §5 sets a 2-year retention for complaints, but it is not implemented. `RecordVersion` keeps every prior value of every record, so data edited out of a note survives in the version history. Intake answers, CSV import rows and withhold notes have no retention period at all. | High | Medium | **High** |
| R2 | Special category or third-party personal data typed into free text (complaint notes, intake answers, withhold notes) and then visible to every role that can read the record. | Medium | Medium | Medium |
| R3 | A subject access request cannot be answered completely, because free text cannot be searched across records. | Medium | Low | Medium |
| R4 | Unauthorised access through account compromise or a role mistake. | Low | Medium | Low |
| R5 | Personal data reaching a published release. | Low | High | Low |
| R6 | Staff feel monitored, because every change is attributed and permanent. | Low | Low | Low |

---

## 6. Measures (Art 35(7)(d))

### 6.1 In place

| Measure | Addresses |
|---|---|
| SSO with MFA at the IdP; deny-by-default identity mapping; session lifetimes; RP-initiated logout | R4 |
| Four-role RBAC at the route layer; audited denials; contributors limited to their own function | R2, R4 |
| Append-only audit and version history; DB grants without UPDATE/DELETE on audit tables in production | Integrity (Art 32). Note: this makes R1 harder |
| Encryption in transit and at rest from the estate; secrets in the estate's store | R4 |
| Publication allowlists; DPO-only release with a confirmation and a row preview; business function only | R5 |
| No personal data in logs; no complainant identity fields | R2 |
| Reviewed code: CI, plus a Claude review on every PR (2026-12-03) | General |

### 6.2 Actions

| # | Action | Risk | Residual risk once done |
|---|---|---|---|
| A1 | **Retention for Cairn's own personal data.** Implement or proceduralise the NFR §5 periods, starting with complaints at 2 years after closure. Set periods for intake submissions and import rows. My proposal: delete raw import rows once the batch is processed, and keep intake answers for the life of the record they produced. **This conflicts with two design docs:** NFR §5 keeps version history and audit events "at least as long as the records they evidence… review at record disposal, not before"; Security Architecture §4 gives the app no UPDATE or DELETE on `AuditEvent`/`RecordVersion`. Removing a closed complaint's notes, or data edited out of a live record, means redacting those snapshots before the parent record is disposed of. **The DPO decides:** (a) redact personal fields in history through a documented, audited procedure run outside the app role (storage limitation wins), or (b) keep history whole and accept the residual risk, recording why. Either way, NFR §5 and Security Architecture §4 get a dated revision to match. Also decide whether this is a build slice or a runbook. | R1 | Low with (a); Medium with (b) |
| A2 | **Free-text guidance.** Add hint text to the complaint notes, the withhold note and the intake free-text questions: describe, don't identify, and no health or other special category details. Extend the existing APD to cover Cairn (§4.2). | R2 | Low |
| A3 | **SAR runbook.** A documented query for finding a person's name or email across Cairn's free text and version history, held in `admin-reference.md`. | R3 | Low |
| A4 | **Pen test and accessibility testing** (backlog §5), already planned before go-live. | R4 | Low |
| A5 | **Transparency.** A paragraph in the pilot comms pack and the staff privacy notice on what Cairn records about users and respondents; mention Cairn in the complaints privacy notice. | R6 | Low |
| A6 | **Reassess at item 15** (notification emails): a new processor path through the mail relay, and email content. | — | — |
| A7 | **Reassess when the breach module is built.** Breach summaries add the people affected by a breach as data subjects, a 6-year retention (NFR §5), and the A2 guidance on the summary field. | — | — |

---

## 7. What changed since the original scoping

| Change | When | Effect on this DPIA |
|---|---|---|
| OIDC SSO: IdP subject stored, security log | 2026-07 | New identifier (§2.2); stronger access control (R4) |
| Intake wizard and CSV import: respondent contact, free-text answers, raw import rows | 2026-07 | New data and R1/R2 exposure; actions A1, A2 |
| Information asset register: IAO link, free-text owner and custodian, supplier contact | 2026-07 | More staff names; never published |
| DUAA alignment: statutory complaints (s164A) | 2026-07 | Complaint notes (§2.2); lawful basis (§4.1) |
| Publication releases: withhold notes, public outputs | 2026-12-03 | New free text (A2); R5 controlled by allowlists |

---

## 8. Sign-off

| Item | Name / date | Notes |
|---|---|---|
| Screening (§1) confirmed | | |
| Lawful basis and special category route (§4) confirmed | | |
| A1 decision on history (a) or (b) |  | Then revise NFR §5 and Security Architecture §4 |
| Actions A1–A7 approved, with owners | | |
| Residual risk accepted | | |
| DPO advice | | |
| Review date | | At go-live, at item 15, and when the breach module is built |
