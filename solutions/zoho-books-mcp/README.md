# Zoho Books MCP servers

Six MCP servers for Zoho Books, one per accounting role. Each server exposes only the API operations its role needs, so an agent working on bank reconciliation never sees invoice or fixed-asset tools.

The split and the per-role process flows are in [docs/source/server-roles-and-process-flows.md](docs/source/server-roles-and-process-flows.md). The operations each role gets come from the capability checklist ([xlsx](docs/source/api-capabilities-checklist.xlsx), [csv](docs/source/api-capabilities-checklist.csv)): every row marked `Yes` becomes one tool.

| Server | Modules | Tools |
| --- | --- | --- |
| `bank-reconciliation` | Bank accounts, bank rules, bank transactions | 56 |
| `purchase-ledger` | Expenses, bills, vendor payments, vendor credits, journals | 23 |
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

1. In the [Zoho API console](https://api-console.zoho.com/), create a Self Client in the data center your organization uses.
2. Generate a grant code with the scopes your servers need, then exchange it for a refresh token. Each manifest's `scopes` field lists the scopes for that server. To print the full set for all six servers, run:

   ```sh
   uv run python -c "import json,glob; print(','.join(sorted({s for f in glob.glob('src/zoho_books_mcp/manifests/*.json') for s in json.load(open(f))['scopes']})))"
   ```

   For least privilege, give each server its own refresh token, generated with only that server's scopes.

3. Set these environment variables for each server:

   | Variable | Value |
   | --- | --- |
   | `ZOHO_CLIENT_ID` | Self Client ID |
   | `ZOHO_CLIENT_SECRET` | Self Client secret |
   | `ZOHO_REFRESH_TOKEN` | Refresh token from step 2 |
   | `ZOHO_ORGANIZATION_ID` | Organization ID, shown under Settings > Organization Profile in Zoho Books |
   | `ZOHO_DATA_CENTER` | One of `com`, `eu`, `in`, `com.au`, `jp`, `ca`, `sa`, `ae`. China (`com.cn`) is not supported because its accounts host is unconfirmed. |

4. Register the servers with Claude Code. Pass the variables with `-e`:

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

## Known limits

- **Not yet verified against a live organization.** The tests mock Zoho's HTTP API. The multipart `JSONString` convention used by tools that take both a file and a JSON body (`create_expense`, `update_expense`, `email_invoice`, `email_credit_note`) follows Zoho's documented pattern but is untested against the live API.
- **Large tool lists.** Listing the tools costs roughly 55k tokens of context for `sales-ledger` and 21k for `bank-reconciliation`, mostly from the invoice and transaction body schemas. Register only the servers an agent's role needs.
- **Only required arguments are checked.** The specs' types are loose, so the server does not validate arguments against the full schema. Zoho rejects malformed input with an error message, which is returned as a tool error.
