# Zoho Books MCP: Server Roles and Process Flows

## The server split

| Server | Contents | Tools (approx.) |
| --- | --- | --- |
| Bank reconciliation | Bank accounts, bank rules, bank transactions | 56 |
| Purchase ledger (AP) | Expenses, bills, vendor payments, vendor credits, journals | 22 |
| Sales ledger (AR) | Invoices, credit notes, customer payments, contact persons | 82 |
| Projects and time | Projects, tasks, time entries | 46 |
| Controller | Chart of accounts, fixed assets, opening balance, transaction locking, CRM integration | 33 |
| Shared reference | Organizations, users, contacts, taxes, currency | 13 |
| **Total** |  | **252** |

The 253 operations selected on the checklist, less `get_employee`, which Zoho's API rejects (see [decisions](decisions.md)), divide into six servers, one per accounting role. Sales ledger is the largest at 82 because invoices carry the most operations, followed by Bank reconciliation (56) and Projects and time (46). Bank reconciliation and Purchase ledger together cover the first four jobs: categorizing bank transactions, attaching receipts, reporting missing attachments, and monitoring bank feeds. Shared reference is a small set of lookups that every role uses.

## Bank reconciliation

This role keeps every bank and credit card account accurate and fully categorized, and raises a flag when a feed stops delivering.

**What it does**

1. Checks each account's bank feed for freshness, noting when it last refreshed and which feeds are inactive or have stopped.
2. Loads a statement by hand for any account whose feed is down, so the account catches up.
3. Reviews each uncategorized transaction and first looks for an existing record it belongs to, such as a bill, invoice or expense, and matches it.
4. Categorizes what is left, as an expense, a vendor or customer payment, or a refund, and sets aside anything unusual or unclear for a person to decide.
5. Spots repeating patterns and proposes bank rules, so those transactions categorize themselves next time.
6. Hands categorized transactions to the next role: expenses and vendor payments go to Purchase ledger for receipts, and customer payments go to Sales ledger.
7. At period end, reconciles each account against its statement.

**Outcomes**

- Broken or stale feeds are reported as soon as they are noticed.
- The uncategorized queue shrinks over time, because rules take over repeated work.
- Each account reconciles to its statement.
- Anything ambiguous reaches a person with the reason it was set aside.

## Purchase ledger (AP)

This role makes sure every purchase has its supporting document and is recorded against the right supplier record.

**What it does**

1. Collects receipt PDFs from the shared SharePoint folder.
2. Identifies each receipt by date, amount and vendor, and finds the categorized transaction it supports.
3. Attaches the PDF to the record the transaction became: the expense for an expense, the bill for a vendor payment, or the journal for a journal entry.
4. Corrects expense details that are wrong or missing, and looks up bills, vendor payments and vendor credits when matching a payment or refund.
5. Runs the missing-attachment check for the current fiscal year, listing every categorized transaction that has no supporting document.
6. Passes unmatched receipts, and transactions that cannot carry an attachment, to a person as an exceptions list.

**Outcomes**

- Each expense and bill payment has its receipt attached.
- A fiscal-year report shows exactly which transactions still lack support.
- The vendor side of the ledger reflects what was actually paid.
- Exceptions are visible in one list rather than found later.

## Sales ledger (AR)

This role takes each sale from invoice to cash: issuing, following up and closing out invoices and credit notes.

**What it does**

1. Raises invoices and sends them to customers, with approval where it is required.
2. Follows up overdue invoices with reminders and closes out those that will not be paid.
3. Issues credit notes and either applies them to invoices or refunds them.
4. Reviews the customer payments that arrive through bank categorization and confirms each landed against the right invoice.
5. Attaches the supporting PDF to the invoice or credit note when a bank transaction was categorized as a customer payment or a credit note refund.
6. Keeps the contact people for each customer up to date.

**Outcomes**

- Invoices go out on time and overdue ones are chased.
- Credit notes are applied or refunded rather than left open.
- Every customer payment is traced to an invoice, with its supporting document.

## Projects and time

This role ties work, time and cost to projects, so effort can be reviewed and billed.

**What it does**

1. Sets up a project for each customer engagement, assigns the people, and breaks the work into tasks.
2. Logs time against tasks, corrects entries, and reviews who spent how much on what.
3. Tracks each task as it moves from open to complete.
4. Links categorized expenses to the project they belong to, so costs sit beside time.
5. Passes reviewed time and project costs to Sales ledger for billing where the project is billable.

**Outcomes**

- Hours and costs are visible per project.
- Time entries are reviewed before they are billed.
- Billing input is ready for Sales ledger without re-keying.

## Controller

This role looks after the structure and integrity of the books: the accounts, the assets and the period controls.

**What it does**

1. Maintains the chart of accounts by adding accounts and activating or deactivating them as the business changes, and reviews activity on an account when something looks wrong.
2. Manages fixed assets through their life: recording a purchase, tracking depreciation and its forecast, and handling a sale, write-off or cancellation.
3. Checks opening balances when investigating starting positions.
4. Checks which periods are locked, so other roles know why a change was refused. It reads lock status but does not change it.
5. Brings customers, vendors and items across from the CRM when they are needed in the books.

**Outcomes**

- The chart of accounts stays clean and current.
- The fixed asset register is up to date, with depreciation visible.
- Closed periods are understood before work is attempted in them.
- CRM records appear in the books without retyping.

## Shared reference

This role gives every other role the same answers to who, what and when, so none of them has to guess.

**What it does**

1. Confirms the organization and its fiscal year, so reports and checks cover the right period.
2. Looks up users, to show who is acting and who owns what.
3. Finds vendors and customers, and adds a new one when a transaction needs it.
4. Looks up tax rates and currencies when transactions are categorized or recorded.

**Outcomes**

- Records are consistent across roles, with no duplicate vendors or guessed details.
- Every role starts from the same facts about the organization.
