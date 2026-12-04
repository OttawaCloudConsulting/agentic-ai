# Zoho Books MCP servers

Six MCP servers for Zoho Books, one per accounting role. Each server exposes only the API operations its role needs, so an agent working on bank reconciliation never sees invoice or fixed-asset tools.

| Server | Modules | Tools |
| --- | --- | --- |
| `bank-reconciliation` | Bank accounts, bank rules, bank transactions | 56 |
| `purchase-ledger` | Expenses, bills, vendor payments, vendor credits, journals | 22 |
| `sales-ledger` | Invoices, credit notes, customer payments, contact persons | 82 |
| `projects-and-time` | Projects, tasks, time entries | 46 |
| `controller` | Chart of accounts, fixed assets, opening balance, transaction locking (read only), CRM integration | 33 |
| `shared-reference` | Organizations, users, contacts, taxes, currency | 13 |

What each role does, and the process flows behind the split, are in [docs/server-roles-and-process-flows.md](docs/server-roles-and-process-flows.md). Why the servers work the way they do is in [docs/decisions.md](docs/decisions.md).

## Install

Requires [uv](https://docs.astral.sh/uv/). From this directory:

```sh
uv tool install .
```

This puts `zoho-books-mcp` on your `PATH`. Run one server with `zoho-books-mcp <server>`, for example `zoho-books-mcp sales-ledger`.

## Get credentials

Each server needs a refresh token. Give each server its own token, generated with only that server's scopes, so a server can never act outside its role.

1. Find your data center: it is the domain you sign in to Zoho Books on. `books.zoho.com` is `com`, `books.zoho.eu` is `eu`, and so on. Canada is `ca`.
2. In the Zoho API console for that data center (for `com`, [api-console.zoho.com](https://api-console.zoho.com/)), create a **Self Client**. Its **Client Secret** tab shows the client ID and secret. All six servers can share one Self Client.
3. On the Self Client's **Generate Code** tab, fill in the form:

   | Field | What to enter |
   | --- | --- |
   | Scope | The server's scopes from the table below, comma-separated with no spaces. |
   | Code expiry duration | Any value. The code only has to last until step 4. |
   | Description | A label such as `zoho-books-mcp sales-ledger`. It identifies the token in Zoho's list of connected apps, which is where you revoke it. |

   Select **Create** and copy the code, or download it.

   | Server | Scope |
   | --- | --- |
   | `bank-reconciliation` | `ZohoBooks.banking.CREATE,ZohoBooks.banking.DELETE,ZohoBooks.banking.READ,ZohoBooks.banking.UPDATE,ZohoBooks.settings.UPDATE` |
   | `purchase-ledger` | `ZohoBooks.accountants.CREATE,ZohoBooks.bills.CREATE,ZohoBooks.bills.READ,ZohoBooks.debitnotes.READ,ZohoBooks.expenses.CREATE,ZohoBooks.expenses.DELETE,ZohoBooks.expenses.READ,ZohoBooks.expenses.UPDATE,ZohoBooks.vendorpayments.READ` |
   | `sales-ledger` | `ZohoBooks.contacts.CREATE,ZohoBooks.contacts.DELETE,ZohoBooks.contacts.READ,ZohoBooks.contacts.UPDATE,ZohoBooks.creditnotes.CREATE,ZohoBooks.creditnotes.DELETE,ZohoBooks.creditnotes.READ,ZohoBooks.creditnotes.UPDATE,ZohoBooks.customerpayments.READ,ZohoBooks.invoices.CREATE,ZohoBooks.invoices.DELETE,ZohoBooks.invoices.READ,ZohoBooks.invoices.UPDATE,ZohoBooks.settings.READ` |
   | `projects-and-time` | `ZohoBooks.projects.CREATE,ZohoBooks.projects.DELETE,ZohoBooks.projects.READ,ZohoBooks.projects.UPDATE,ZohoBooks.settings.CREATE,ZohoBooks.settings.DELETE,ZohoBooks.settings.READ,ZohoBooks.settings.UPDATE` |
   | `controller` | `ZohoBooks.accountants.CREATE,ZohoBooks.accountants.READ,ZohoBooks.accountants.UPDATE,ZohoBooks.contacts.CREATE,ZohoBooks.fixedasset.CREATE,ZohoBooks.fixedasset.DELETE,ZohoBooks.fixedasset.READ,ZohoBooks.fixedasset.UPDATE,ZohoBooks.settings.CREATE,ZohoBooks.settings.READ` |
   | `shared-reference` | `ZohoBooks.contacts.CREATE,ZohoBooks.contacts.READ,ZohoBooks.settings.READ` |

4. Before the code expires, exchange it for a refresh token. Send the request to your data center's accounts host: `accounts.zoho.com`, `accounts.zoho.eu`, `accounts.zoho.in`, `accounts.zoho.com.au`, `accounts.zoho.jp`, `accounts.zohocloud.ca`, `accounts.zoho.sa` or `accounts.zoho.ae`. For `com`:

   ```sh
   curl -s https://accounts.zoho.com/oauth/v2/token \
     --data-urlencode grant_type=authorization_code \
     --data-urlencode "client_id=$ZOHO_CLIENT_ID" \
     --data-urlencode "client_secret=$ZOHO_CLIENT_SECRET" \
     --data-urlencode "code=<grant code>"
   ```

   The request must be form-encoded as shown. Sending the downloaded JSON file as the body returns an error page. Copy `refresh_token` from the response; Zoho shows it only once and it does not expire, so store it like a password. If the response is an error:

   - `invalid_client`: the request went to another data center's accounts host.
   - `invalid_code`: the code expired or was already used. Generate a new one.

5. Repeat steps 3 and 4 for each server.

## Register with Claude Code

Each server reads its configuration from these environment variables:

| Variable | Value |
| --- | --- |
| `ZOHO_CLIENT_ID` | Self Client ID |
| `ZOHO_CLIENT_SECRET` | Self Client secret |
| `ZOHO_REFRESH_TOKEN` | The refresh token for this server |
| `ZOHO_ORGANIZATION_ID` | Organization ID, shown under Settings > Organization Profile in Zoho Books |
| `ZOHO_DATA_CENTER` | One of `com`, `eu`, `in`, `com.au`, `jp`, `ca`, `sa`, `ae` |
| `ZOHO_UPLOAD_DIR` | Optional. The only directory tools may upload files from. Leave unset to disable uploads. |

Register each server an agent's role needs, with its own token:

```sh
claude mcp add zoho-books-sales-ledger \
  -e ZOHO_DATA_CENTER=com -e ZOHO_ORGANIZATION_ID=... \
  -e ZOHO_CLIENT_ID=... -e ZOHO_CLIENT_SECRET=... -e ZOHO_REFRESH_TOKEN=... \
  -- zoho-books-mcp sales-ledger
```

If a variable is missing or the data center is unknown, the server exits with a message naming the problem.

## Using the tools

- Each tool makes one Zoho Books request. The organization ID is added from configuration, so tools never ask for it.
- Read tools are marked read-only and delete tools are marked destructive, so MCP clients can ask before running them. Other writes are not marked either way.
- Tools that upload a file take a path inside `ZOHO_UPLOAD_DIR`, relative to it or absolute. Paths that resolve outside it, including through symlinks, are refused, so a tool such as `email_invoice` cannot send arbitrary local files.
- List tools accept Zoho's filter variants, such as `date_start` and `date_end` on `list_expenses`, as separate arguments. Arguments a tool does not declare are rejected rather than ignored.
- PDF and image responses come back as embedded resources. Zoho errors come back as tool errors with Zoho's message.

## Known limits

- **Writes are not yet verified against a live organization.** All read tools that need no arguments, and reads by ID, have been run live. Writes, including file uploads sent with a JSON body, have been tested only against a mocked API. See [docs/decisions.md](docs/decisions.md#what-has-been-verified).
- **Large tool lists.** Listing the tools costs roughly 55k tokens of context for `sales-ledger` and 21k for `bank-reconciliation`, mostly from the invoice and transaction body schemas. Register only the servers an agent's role needs.
- **Argument values are not validated.** The server checks that required arguments are present and that no undeclared ones are passed. Malformed values are rejected by Zoho, and its message is returned as the tool error.
