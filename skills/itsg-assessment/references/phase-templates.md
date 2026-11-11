# Phase Output Templates

Output templates for each phase of the ITSG-33 compliance assessment. All output goes to `docs/compliance/`.

## Citation Format

Applies to every phase output; `scripts/verify_exhibits.py` checks the rules marked (checked).

- A file citation names the path and an exact line range: `` `aws/x.json:6-7` ``. A citation without a range is allowed only for a whole-file absence or count claim, and then carries a query exhibit.
- Ranges use a hyphen inside one code span: `` `:128-135` ``, never `` `:128`–`135` `` (checked).
- Paths: Phase 2 and Phase 3 cite evidence relative to `docs/evidence/` (`aws/...`, `code/{repo}@{commit}/...`) and documents relative to `docs/`; Phase 4 cites from the assessment root (`docs/evidence/...`, `docs/...`). A repository path always carries the `code/` prefix in Phase 2, Phase 3 and Phase 4 (checked); Phase 1 cites repositories as `{repo}@{commit}/...` with the exhibit `file` still under `code/`.
- A questionnaire citation points at the response text: the first non-empty line after `Response:`, or the range of the response. Never the `Response:` label line itself (checked).
- A checkpoint statement cites `attestations.md` and its date (see Attestations). Never cite a phase output as the source of an attestation.
- A document whose terms forbid excerpts is cited by title and page (`p. 4`); a citation of it without a page is incomplete (checked).
- A reference to another phase output names the section, not a line (checked).

## Attestations

**File:** `docs/compliance/attestations.md`

Append-only record of statements made by the user or system owner at a checkpoint, outside the questionnaires.
Each entry has a date, who stated it, and the statement verbatim; an existing entry is never edited, and a correction is a new dated entry.

```markdown
# Attestations

## YYYY-MM-DD — [role, e.g. system owner], [checkpoint, e.g. Phase 1]

- "[statement, verbatim]"
- "[statement, verbatim]"
```

Outputs cite an entry as `` `attestations.md` (YYYY-MM-DD) `` (Phase 4: `` `docs/compliance/attestations.md` (YYYY-MM-DD) ``) with provenance `attested`, quoting the statement inline.

## Evidence Exhibits

Applies to every phase output.
Every `code`, `config` or `documented` citation that names a file carries an exhibit: the cited content, quoted, so a reader sees the evidence without opening the file.
An `attested` citation is quoted verbatim inline, in the cell or sentence that cites it, and has no exhibit.
A document whose terms forbid excerpts (for example AWS Artifact reports) is cited by title and page, without an exhibit.
Exhibits quote evidence and source documents only, never the assessment outputs under `docs/compliance/`.
A reference to another phase output names the file and section, never a line: `` `phase1-discovery.md` (Trust Boundaries) ``. Phase outputs change length whenever exhibits are added, so a line number into them goes stale.

**Markers.** The citation keeps its path and line range and adds a marker, `(Exhibit N)`; several exhibits for one citation share one marker, `(Exhibit 2, Exhibit 3)`.
Numbering restarts at 1 in each Phase 4 document, Phase 2 control and Phase 3 entry, and runs through the whole Phase 1 document.
An exhibit keeps its number wherever it appears.

**Placement and grouping.**

- Phase 4: under `### Exhibits`, between Artifacts and References, grouped by Control Requirement. Each group heading is `####` followed by the requirement text exactly as in the Artifacts table, bold markers removed and each `<br>` replaced by a space. Under it, each exhibit that requirement's row marks, as `##### Exhibit N`. An exhibit marked by several requirements is repeated under each. A requirement with no exhibits has no group.
- Phase 2: at the end of the control, after the pending line, grouped by component: `#### {component}` (the Component cell of the row), then `##### Exhibit N` for each exhibit that row marks; exhibits cited only in the Notes go under `#### Notes`.
- Phase 3: at the end of the entry, after References, as `#### Exhibit N`, in marker order.
- Phase 1: at the end of the section that cites them, as `Exhibit N` headings one level below the section heading (`####` under a `###` section, `#####` under a `####` section).

````markdown
### Exhibits

#### (C) The organization establishes conditions for group and role membership.

##### Exhibit 6 — `docs/evidence/code/web-app@1a2b3c4d/docs/security/admin-access.md:128-135`

```markdown
1. The administrator signs in to **the web console** and self-registers. ...
```
````

The exhibit title names the path and line range exactly as cited.
The fence carries a language tag where one applies (`ts`, `js`, `hcl` for `.tf`, `.hcl` and `.tfvars`, `json`, `yaml`, `markdown`, `nginx`, `sh`).
When the content itself contains a backtick fence, use a longer fence (four or more backticks).
Count line ranges with the same line splitting used to read them; a file without a trailing newline still has a last line.

**What to quote.**

- Code and documents: the full cited line range, not truncated.
- Structured output (AWS describe output, JSON, YAML): only the values the claim relies on, as the contiguous lines that hold them; include the object's name or ID line when the file holds several objects and the values alone do not identify which one. Where the claim covers a list (100 groups, 31 services), quote one representative element as the example and state the total in the title, e.g. `(1 of 100)`.
- Compressed or very large output (`.json.gz` finding exports): a small sample of one or two records, and the query or command that produced any count the claim states.
- A count or derived value is shown as the query and its output, titled `` `path` — query ``. A Phase 1, Phase 2 or Phase 3 query runs from `docs/evidence/` and uses paths relative to it; a Phase 4 query runs from the assessment root and uses `docs/evidence/...` paths. The displayed command must reproduce the displayed output when run from that directory.
- When the cited lines do not hold what the claim says, find the lines that do and correct the citation at its source (Phase 2 for evidence carried into later phases), then quote the corrected range.
- The same exhibit is repeated in every output that cites it; each document stands alone.
- At most 40 exhibits per Phase 4 document, Phase 2 control, Phase 3 entry or Phase 1 section (the lowest-level heading block holding the citation; bold text is not a heading). When the citations would need more, keep exhibits in this order until the limit: evidence that shows a requirement is not met, then one exhibit per component, then the rest in citation order. A citation beyond the limit keeps its path and line range without a marker.

**Redaction.** Replace secret values only, with `<redacted>`: passwords, private keys, tokens, client secrets, API keys and credentials inside connection strings.
Account IDs, ARNs, tenant IDs, resource names and configuration values stay as they are.

**Missing sources.** When a cited file is not in the assessment's evidence directory, retrieve it read-only from the source repository at the cited commit (`git show <commit>:<path>`; `git log --follow`, `/graphify query` or any code-search tool to locate a moved path), copy it into the evidence directory under the same `{repo}@{commit}/` path, and add it to the evidence manifest where one exists.
A citation whose file cannot be retrieved keeps the citation, states that it was not retrieved, and has no exhibit.

## Phase 1 — Architecture Discovery

**File:** `docs/compliance/phase1-discovery.md`

```markdown
# Phase 1: Architecture Discovery

**Project:** [system name]
**Assessed:** YYYY-MM-DD
**Scope:** [paths and docs assessed; how scope was determined]
**Tech Stack:** [detected technologies]

## System Architecture

[Narrative description of the system derived from code and docs analysis]

### Component Inventory

| Component | Class | Location | Language / Runtime | Deployed By | Source In Scope |
|---|---|---|---|---|---|
| [e.g., api-service] | Application | apps/api/ | Node.js 22 / Express | live/api/ (ECS) | Yes |
| [e.g., network] | Infrastructure | live/network/ | Terraform | Pipeline | Yes |
| [e.g., vendor-server] | Application | image registry.example/vendor:5.1 | Java | live/vendor/ (ECS) | No — config and docs only |

### Application Security Surfaces

One table per application component. Mark absent surfaces "None" — they drive Not Applicable decisions in Phase 2.

#### [Component]

| Surface | Finding | Evidence | Provenance |
|---|---|---|---|
| Entry points | [e.g., REST API on :8443, externally reachable via ALB] | src/server.ts:40 | code |
| Authentication | [e.g., OIDC via Cognito; no local passwords] | src/auth/oidc.ts:12 | code |
| Authorization | | | |
| Sessions | | | |
| Input handling | | | |
| Data | | | |
| Cryptography and secrets | | | |
| Outbound integrations | | | |
| Logging and audit | | | |
| Error handling | | | |
| Supply chain | | | |

### Doc / Code Discrepancies

[Components or behaviours described in docs but not found in code, or contradicted by code]

### AWS Services Detected

| Service | Usage | Configuration Source | Region |
|---|---|---|---|
| [e.g., Route53] | DNS hosting | configs/*.yaml | ca-central-1 |

### Data Residency

| Resource | Region | Protected B Eligible | Notes |
|---|---|---|---|
| [e.g., S3 bucket] | ca-central-1 | Yes | GC data residency requirement met |

### Data Flows

[Describe how data moves through the system — deployments, DNS resolution, pipeline stages]

### Trust Boundaries

[Identify trust boundary crossings — cross-account, cross-network, external integrations]

### Security-Relevant Findings

[One `####` sub-section per domain, in this order, omitting a domain with no findings. Under each, one bullet per finding; each citation carries an (Exhibit N) marker and the domain's exhibits follow its list, per Evidence Exhibits]

#### Identity and authentication

#### Access control and privilege

#### Network

#### Data protection

#### Logging, monitoring and response

#### Configuration and change management

#### Resilience
```

## Phase 2 — Control Mapping

**File:** `docs/compliance/phase2-control-mapping.md`

```markdown
# Phase 2: ITSG-33 Control Mapping (CCCS Medium Profile)

**Project:** [system name]
**Assessed:** YYYY-MM-DD
**Control Pool:** [CCCS Medium Cloud Profile, N controls | supplied list: path, N controls]
**Jurisdiction:** Canadian GC — Protected B data classification
**Data Residency:** ca-central-1 (default); flag any resources outside Canadian AWS regions

## Applicability Summary

| Applicability | Count |
|---|---|
| Applicable | X |
| Organizational | X |
| Not Applicable | X |
| Outside CCCS Medium profile (supplied list only) | X |

## Posture Summary

Counts cover Applicable controls. A control assessed against several components takes its weakest component status.

| Status | Count | Percentage |
|---|---|---|
| Implemented | X | X% |
| Partially Implemented | X | X% |
| Not Implemented | X | X% |

## Inheritance Summary

| Category | Count |
|---|---|
| AWS Inherited | X |
| AWS Shared | X |
| Customer Implemented | X |
| GC Org-level | X |

## Controls Requiring System-Owner Input

Questionnaire responses ingested: [YYYY-MM-DD — X answered, X partial, X unanswered; written by the script]

| Control | Question | Response |
|---|---|---|
| AC-2 | [Specific record, policy or role the system owner must provide] | [answered / partial / unanswered — written by `questionnaire.py ingest --update-mapping`] |

## Control Family: AC — Access Control

### AC-12: Session Termination

- **Applies to:** [component, component]
- **Inheritance:** [AWS Inherited / Shared / Customer / GC Org-level]

| Component | Status | Evidence | Provenance |
|---|---|---|---|
| [api-service] | [Implemented / Partially / Not Implemented] | [file:line — what it implements (Exhibit 1)] | [code / config / documented / attested] |

- **Notes:** [Caveats, assumptions, or dependencies]
- **Pending system-owner input:** [What is still awaited, and questionnaire/{Family}-questionnaire.md. Exactly one per input-table control with anything awaited, whatever its Response label; omit when nothing is awaited. The only form for "input needed"]

[#### {component}, then ##### Exhibit N — `path:lines` with its fenced content, for each row that marks an exhibit, per Evidence Exhibits]

[Repeat for each Applicable control in each family]

### Not Applicable and Organizational — AC

| Control | Title | Decision | Reason |
|---|---|---|---|
| AC-18 | Wireless Access | Not Applicable | No component operates wireless networks |
| AC-1 | Access Control Policy and Procedures | Organizational | Policy obligation; not evidenced in code<br>**Pending system-owner input:** approved access control policy and its review record — questionnaire/AC-questionnaire.md |

A decision-table-only control carries its attested note and pending marker in the Reason cell, on one line: `<br>` between items, `\|` for any pipe.

[Repeat per family]
```

## Phase 3 — Gap Analysis

**File:** `docs/compliance/phase3-gap-analysis.md`

```markdown
# Phase 3: Gap Analysis — ITSG-33 / CCCS Medium

**Project:** [repo name]
**Assessed:** YYYY-MM-DD

## Risk Summary

Counts exclude open items awaiting system-owner input.

| Risk Rating | Count |
|---|---|
| Critical | X |
| High | X |
| Medium | X |
| Low | X |

## Open Items — Awaiting System-Owner Input

Controls with a **Pending system-owner input** marker and no gap shown by code or config. Not risk-rated until the response arrives. A control that also has a gap shown by code or config stays in Remediation Priority, with the pending item named in its Gap Description.

| Control | Component | Current Status | Awaiting | Questionnaire |
|---|---|---|---|---|
| [ID] | [component] | [Partially Implemented / Not Implemented] | [record, policy or role still needed] | questionnaire/{Family}-questionnaire.md |

## Remediation Priority

[Ordered list of gaps by risk rating (Critical first), then by effort (Low effort first within same risk)]

### [Control ID]: [Control Name]

**Component:** [affected component(s)]
**Status:** Not Implemented / Partially Implemented
**Risk Rating:** Critical / High / Medium / Low
**Effort:** Low (< 1 day) / Medium (1-3 days) / High (3+ days)

**Gap Description:**
[What is missing and why it matters for CCCS Medium compliance; each evidence citation carries an (Exhibit N) marker]

**Remediation Recommendation:**
[Specific, actionable guidance — reference AWS services, CDK constructs, or configuration changes]

**References:**
- [CCCS guidance link or ITSG-33 control description]
- [AWS Well-Architected or Security Reference Architecture]

[#### Exhibit N — `path:lines`, with its fenced content, for each citation in the entry, per Evidence Exhibits]
```

### Risk Rating Criteria

| Rating | Criteria |
|---|---|
| **Critical** | Direct exposure of Protected B data, no compensating control, actively exploitable |
| **High** | Missing control with no compensating control, significant blast radius |
| **Medium** | Partially implemented or has compensating control but not fully compliant |
| **Low** | Missing enhancement or optimization, minimal security impact |

## Executive Summary

**File:** `docs/compliance/assessment-summary.md`

```markdown
# ITSG-33 Compliance Assessment Summary

**Project:** [repo name]
**Date:** YYYY-MM-DD
**Framework:** ITSG-33 / CCCS Medium Cloud Profile
**Scope:** [components assessed]
**Control Pool:** [source, N controls]

## Compliance Posture

| Metric | Value |
|---|---|
| Controls in Pool | X |
| Applicable | X |
| Organizational | X |
| Implemented | X (X%) |
| Partially Implemented | X (X%) |
| Not Implemented | X (X%) |
| Not Applicable | X (X%) |
| Pending System-Owner Input | X (of X questionnaire entries; X answered, X partial) |

## Risk Dashboard

Gaps exclude open items awaiting system-owner input.

| Risk Rating | Gaps |
|---|---|
| Critical | X |
| High | X |
| Medium | X |
| Low | X |

## Top Priority Remediations

[Top 5 gaps ordered by risk, with one-line summary and effort indicator]

## Inheritance Profile

| Category | Controls |
|---|---|
| AWS Inherited | X |
| AWS Shared (configured) | X |
| Customer Implemented | X |
| GC Organization-Level | X |

## Assessment Artifacts

| Document | Path |
|---|---|
| Architecture Discovery | docs/compliance/phase1-discovery.md |
| Control Mapping | docs/compliance/phase2-control-mapping.md |
| Gap Analysis | docs/compliance/phase3-gap-analysis.md |
| System-Owner Questionnaires | docs/compliance/questionnaire/ |
```

## Phase 4 — Evidence Document

**File:** `docs/compliance/package/documents/{Family}/{Family}-{ControlId}[-{Enhancement}]-{Title_with_underscores}.md`, e.g. `AC/AC-2-1-Account_Management_Automated_System_Account_Management.md`

`scripts/evidence_docs.py scaffold` generates this structure; the model fills only the Evidential Response, References and Dictionary.

```markdown
# {Family}-{ControlId}-{Enhancement} - Title

Family: {Family}
Solution: {System name from Phase 1}
Date: {Date of last change, updated with each write/edit}
Status: {NOT-STARTED | DRAFT | APPROVED}

## Definition:

{Text and Bullet Points from Control, identical to source}

### Guidance

{Text and Bullet Points from Supplemental Guidance, identical to source}

## Evidential Response

### Description

{Narrative and rationale as to why the evidence below satisfies the above requirements}

### Artifacts

| Control Requirement | Response |
| --- | --- |
| **{Control Requirement Text}** | Provenance tag, file:line and what it shows, with an (Exhibit N) marker; or an embedded image; or an attested response quoted verbatim |

### Exhibits

{#### {Control Requirement Text}, then ##### Exhibit N — `path:lines` with its fenced content, for each exhibit that requirement's row marks, per Evidence Exhibits; omit this section when no row marks an exhibit}

### References

{URLS to external documentation and/or evidence}

## Dictionary of Definitions

{Section that provides explanation of Acronyms and Domain Specific terms for the reader/assessor}
```

### Artifacts Row Examples

| Control Requirement | Response |
| --- | --- |
| **(A) The information system automatically terminates a user session after a maximum of 24 hours of inactivity or upon request by the user.** | `code` — `apps/api/src/auth/session.ts:42` sets `absoluteTimeout: 8h`, `idleTimeout: 30m` (Exhibit 1); logout revokes the refresh token, `session.ts:88` (Exhibit 2). |
| **(B) The organization assigns account managers for information system accounts.** | Evidence: account manager assignments are held by the system owner, not in code. Request the current account-manager register from the system owner, or the Entra ID group ownership export (Entra admin centre > Groups > Owners). |
| **(A) The information system enforces approved authorizations for logical access.** | `config` — `docs/evidence/aws/elbv2.describe-rules.json:14` — the listener rule requires Cognito authentication (Exhibit 3) (`aws elbv2 describe-rules`, 2026-09-22, account 123456789012, ReadOnly). |

## System Owner Questionnaire

**Files:** `docs/compliance/questionnaire/{Family}-questionnaire.md` (one per family)

Generated by `scripts/questionnaire.py generate` after Phase 2 control mapping. Gathers organizational context, policies, and procedural evidence that cannot be derived from code or configuration alone.

```markdown
# ITSG-33 System Owner Questionnaire — {Family Full Title}

**Control Family:** {Family}
**Project:** {system name}
**Date:** {YYYY-MM-DD}

This questionnaire gathers organizational context, policies, and procedural evidence for the {Family Full Title} control family that cannot be derived from code or configuration alone.
Responses will complete the Phase 2 control mapping and inform the Phase 3 gap analysis.

Please provide specific, verifiable answers where possible.
Reference organizational policies, procedures, records, or responsible roles by name.
If evidence does not exist, state "Not implemented" rather than leaving blank.

---

## Background

{Introductory paragraph explaining what this family's questions establish and why organizational input is needed}

---

**Control ID:** {control-id}
**Description:** {control title from catalogue}
Question: {question from phase2-control-mapping.md}
**Response:**




---

**Control ID:** {control-id}
**Description:** {control title from catalogue}
Question: {question from phase2-control-mapping.md}
**Response:**




---

[Repeat for each control in this family]

---

## Submission

Return completed questionnaire to the assessment team.
Responses inform the Phase 2 control-mapping status and Phase 3 gap analysis.
```

**Directory structure after generation:**

```
docs/compliance/questionnaire/
├── AC-questionnaire.md
├── AU-questionnaire.md
├── CM-questionnaire.md
├── CP-questionnaire.md
├── IA-questionnaire.md
├── IR-questionnaire.md
└── ... (one file per family with controls requiring input)
```

### Questionnaire Generation Steps

`scripts/questionnaire.py generate` writes everything above except the Background paragraph: it reads the Control and Question columns of the "Controls Requiring System-Owner Input" table, looks up each title in `assets/cccs-medium-controls.json`, groups by family prefix, and writes one file per family. New files carry `<!-- PENDING -->` under Background; replace it with the family introductory paragraph below.

An existing file is never rewritten, so collected responses survive a re-run. New controls are appended before Submission; controls dropped from the mapping are reported and left in place. Don't hand-edit entries the script owns (Control ID, Description) or a system owner's response.

`scripts/questionnaire.py ingest` parses responses back. An entry is `answered` (non-empty response), `partial` (response contains a placeholder marker: a `<placeholder>` such as `<define procedure>`, TBD or TODO in any case, or `???`), or `unanswered` (empty). Fenced code blocks in a response are reviewer notes. The JSON reports them separately, and their markers still count toward `partial`. `check` confirms each input-table control carries the right number of **Pending system-owner input** markers. Bold and plain labels (`**Control ID:**` / `Control ID:`) both parse, since respondents often edit the formatting.

### Family Introductory Paragraph

Write one paragraph per family, replacing `<!-- PENDING -->`, from that family's own questions: the topics they cover, and what the responses confirm about organizational practice beyond what the code shows.

Example (AC): "The following questions establish account management procedures, session controls and access restrictions. Your responses confirm whether organizational policies and manual procedures exist to supplement the technical controls observed in code."
