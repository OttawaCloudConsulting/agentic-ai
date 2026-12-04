# Zoho Books MCP servers

Six MCP servers for Zoho Books, one per accounting role. Each server exposes only the API operations its role needs, so an agent working on bank reconciliation never sees invoice or fixed-asset tools.

The split and the per-role process flows are in [docs/source/server-roles-and-process-flows.md](docs/source/server-roles-and-process-flows.md). The operations each role gets come from the capability checklist ([xlsx](docs/source/api-capabilities-checklist.xlsx), [csv](docs/source/api-capabilities-checklist.csv)): every row marked `Yes` becomes one tool.

| Server | Modules | Tools |
| --- | --- | --- |
| `bank-reconciliation` | Bank accounts, bank rules, bank transactions | 56 |
| `purchase-ledger` | Expenses, bills, vendor payments, vendor credits, journals | 22 |
| `sales-ledger` | Invoices, credit notes, customer payments, contact persons | 82 |
| `projects-and-time` | Projects, tasks, time entries | 46 |
| `controller` | Chart of accounts, fixed assets, opening balance, transaction locking, CRM integration | 33 |
| `shared-reference` | Organizations, users, contacts, taxes, currency | 13 |

## How it works

`scripts/generate_manifests.py` reads the vendored OpenAPI specs in `docs/source/openapi/` and the checklist CSV. It writes one JSON manifest per server to `src/zoho_books_mcp/manifests/`. Each tool in a manifest records its HTTP method, path, arguments, input schema, operation type and OAuth scope. The generator stops if a selected operation is missing from the specs, if a module is assigned to no server, or if any server's tool count differs from the design.

The runtime is the same for every server. `zoho-books-mcp <server>` loads that server's manifest, refreshes an OAuth access token, and turns each tool call into one Zoho Books request with `organization_id` added from configuration.

- Read tools are marked read-only and delete tools are marked destructive. Every other tool is left as possibly destructive, because Zoho tags state changes such as `mark_invoice_void` as creates. MCP clients can use these hints to ask before running a tool.
- Arguments whose spec type is a binary file take a local file path. The file is uploaded as multipart form data, and a JSON `body`, if given, is sent beside it as `JSONString`.
- PDF and image responses come back as embedded resources. Zoho error codes come back as tool errors with Zoho's message.

## Setup

1. In the [Zoho API console](https://api-console.zoho.com/), create a Self Client in the data center your organization uses. The **Client Secret** tab shows its client ID and secret.
2. On the Self Client's **Generate Code** tab, fill in the form:

   | Field | What to enter |
   | --- | --- |
   | Scope | The scopes for the server, comma-separated with no spaces. Copy them from the table below. |
   | Code expiry duration | Any value. The code only needs to last until you run the exchange in step 3, so pick the longest if you need time to set up the command. |
   | Description | A label for the token, for example `zoho-books-mcp sales-ledger`. It shows in Zoho's list of connected apps, which is where you revoke it later. |

   Select **Create**, choose your organization's Zoho Books portal if asked, and copy the grant code.

   For least privilege, give each server its own refresh token: repeat steps 2 and 3 once per server, pasting only that server's scopes. Scopes for each server:

   | Server | Scope |
   | --- | --- |
   | `bank-reconciliation` | `ZohoBooks.banking.CREATE,ZohoBooks.banking.DELETE,ZohoBooks.banking.READ,ZohoBooks.banking.UPDATE,ZohoBooks.settings.UPDATE` |
   | `purchase-ledger` | `ZohoBooks.accountants.CREATE,ZohoBooks.bills.CREATE,ZohoBooks.bills.READ,ZohoBooks.debitnotes.READ,ZohoBooks.expenses.CREATE,ZohoBooks.expenses.DELETE,ZohoBooks.expenses.READ,ZohoBooks.expenses.UPDATE,ZohoBooks.vendorpayments.READ` |
   | `sales-ledger` | `ZohoBooks.contacts.CREATE,ZohoBooks.contacts.DELETE,ZohoBooks.contacts.READ,ZohoBooks.contacts.UPDATE,ZohoBooks.creditnotes.CREATE,ZohoBooks.creditnotes.DELETE,ZohoBooks.creditnotes.READ,ZohoBooks.creditnotes.UPDATE,ZohoBooks.customerpayments.READ,ZohoBooks.invoices.CREATE,ZohoBooks.invoices.DELETE,ZohoBooks.invoices.READ,ZohoBooks.invoices.UPDATE,ZohoBooks.settings.READ` |
   | `projects-and-time` | `ZohoBooks.projects.CREATE,ZohoBooks.projects.DELETE,ZohoBooks.projects.READ,ZohoBooks.projects.UPDATE,ZohoBooks.settings.CREATE,ZohoBooks.settings.DELETE,ZohoBooks.settings.READ,ZohoBooks.settings.UPDATE` |
   | `controller` | `ZohoBooks.accountants.CREATE,ZohoBooks.accountants.READ,ZohoBooks.accountants.UPDATE,ZohoBooks.contacts.CREATE,ZohoBooks.fixedasset.CREATE,ZohoBooks.fixedasset.DELETE,ZohoBooks.fixedasset.READ,ZohoBooks.fixedasset.UPDATE,ZohoBooks.settings.CREATE,ZohoBooks.settings.READ` |
   | `shared-reference` | `ZohoBooks.contacts.CREATE,ZohoBooks.contacts.READ,ZohoBooks.settings.READ` |

   These come from each manifest's `scopes` field. If you change the checklist and regenerate, print the current list for a server with:

   ```sh
   uv run python -c "import json,sys; print(','.join(json.load(open(f'src/zoho_books_mcp/manifests/{sys.argv[1]}.json'))['scopes']))" sales-ledger
   ```

   To use one token for all six servers instead, combine the scopes with:

   ```sh
   uv run python -c "import json,glob; print(','.join(sorted({s for f in glob.glob('src/zoho_books_mcp/manifests/*.json') for s in json.load(open(f))['scopes']})))"
   ```

3. Before the code expires, exchange it for a refresh token. Send the request to the accounts host for your data center: `accounts.zoho.com`, `accounts.zoho.eu`, `accounts.zoho.in`, `accounts.zoho.com.au`, `accounts.zoho.jp`, `accounts.zohocloud.ca`, `accounts.zoho.sa` or `accounts.zoho.ae`. For example, in Canada:

   ```sh
   curl -s https://accounts.zohocloud.ca/oauth/v2/token \
     --data-urlencode grant_type=authorization_code \
     --data-urlencode "client_id=$ZOHO_CLIENT_ID" \
     --data-urlencode "client_secret=$ZOHO_CLIENT_SECRET" \
     --data-urlencode "code=<grant code>"
   ```

   Copy `refresh_token` from the response. A response of `{"error":"invalid_code"}` means the code expired or was already used, so generate a new one. The refresh token does not expire, so store it like a password.

4. Set these environment variables for each server:

   | Variable | Value |
   | --- | --- |
   | `ZOHO_CLIENT_ID` | Self Client ID |
   | `ZOHO_CLIENT_SECRET` | Self Client secret |
   | `ZOHO_REFRESH_TOKEN` | Refresh token from step 3 |
   | `ZOHO_ORGANIZATION_ID` | Organization ID, shown under Settings > Organization Profile in Zoho Books |
   | `ZOHO_DATA_CENTER` | One of `com`, `eu`, `in`, `com.au`, `jp`, `ca`, `sa`, `ae`. China (`com.cn`) is not supported because its accounts host is unconfirmed. |

5. Register the servers with Claude Code. Pass the variables with `-e`:

   ```sh
   uv sync
   for s in shared-reference bank-reconciliation purchase-ledger sales-ledger projects-and-time controller; do
     claude mcp add "zoho-books-$s" -e ZOHO_DATA_CENTER=ca -e ZOHO_ORGANIZATION_ID=... \
       -e ZOHO_CLIENT_ID=... -e ZOHO_CLIENT_SECRET=... -e ZOHO_REFRESH_TOKEN=... \
       -- "$PWD/.venv/bin/zoho-books-mcp" "$s"
   done
   ```

## Changing what a server can do

1. Change the `Need?` column in the checklist, and the module-to-server table in `scripts/generate_manifests.py` if a module moves.
2. Export the checklist to `docs/source/api-capabilities-checklist.csv`, update the `expected` counts in the generator, then run:

   ```sh
   uv run python scripts/generate_manifests.py
   uv run pytest
   ```

The tests fail if the committed manifests drift from what the specs and the checklist produce, or if the six servers together do not expose exactly the checklist's `Yes` operations.

## Live read-only checks

`tests/test_live_readonly.py` runs against a real organization and only calls tools whose operation type is `read` and whose method is GET. It checks that:

- every read tool that needs no arguments succeeds, on every server
- for each main record type, an ID taken from a list call can be read back with the matching `get_` tool, so path arguments are filled correctly
- `get_organization` returns the organization in `ZOHO_ORGANIZATION_ID`
- each server's refresh token is refused by modules outside its own scopes

Point `ZOHO_LIVE_CREDENTIALS` at a JSON file outside the repository with one refresh token per server, then run the `live` tests:

```json
{"data_center": "com", "organization_id": "...", "client_id": "...", "client_secret": "...",
 "refresh_tokens": {"bank-reconciliation": "...", "controller": "...", "projects-and-time": "...",
                    "purchase-ledger": "...", "sales-ledger": "...", "shared-reference": "..."}}
```

```sh
ZOHO_LIVE_CREDENTIALS=/path/to/credentials.json uv run pytest -m live -rsx
```

Without the variable, the live tests are skipped. A read by ID is skipped when the organization has no records of that type.

The live checks found two places where Zoho's API differs from its spec. The generator corrects both, so they survive regeneration:

- `list_bank_account_match_filters` needs an `account_id` query parameter the spec omits. `MISSING_PARAMS` adds it.
- `get_employee` is rejected with HTTP 405. `UNSUPPORTED_OPERATIONS` leaves it out, so `purchase-ledger` has 22 tools rather than the 23 on the checklist. Use `list_employees` instead.

## Known limits

- **Writes not yet verified against a live organization.** Reads are covered by the live checks above, but every write is tested only against a mocked API. The multipart `JSONString` convention used by tools that take both a file and a JSON body (`create_expense`, `update_expense`, `email_invoice`, `email_credit_note`) follows Zoho's documented pattern but is untested against the live API.
- **Large tool lists.** Listing the tools costs roughly 55k tokens of context for `sales-ledger` and 21k for `bank-reconciliation`, mostly from the invoice and transaction body schemas. Register only the servers an agent's role needs.
- **Only required arguments are checked.** The specs' types are loose, so the server does not validate arguments against the full schema. Zoho rejects malformed input with an error message, which is returned as a tool error.
