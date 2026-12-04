# Decisions

Why the servers are built the way they are. The role split and per-role process flows are in [server-roles-and-process-flows.md](server-roles-and-process-flows.md).

## One server per accounting role

Each role gets its own server exposing only the Zoho Books operations that role needs, so an agent reconciling the bank never sees invoice or fixed-asset tools. The operations come from the capability checklist ([api-capabilities-checklist.xlsx](api-capabilities-checklist.xlsx)): each row marked `Yes` is one tool, assigned to a server by its module. The one `Maybe` row (Categories) was left out.

## Tool definitions ship as manifests

Each server's tools are a JSON manifest in `src/zoho_books_mcp/manifests/`, generated once from Zoho's published Books API v3 OpenAPI specs. A manifest records each tool's HTTP method, path, arguments, input schema and OAuth scope, and one shared runtime serves all six. To change what a server can do, edit its manifest.

Two things the generated manifests missed were added by hand after review. Zoho's list filters have variants, such as `date_start` and `date_end` for `date`, that the specs mention only in a parameter's description. Each variant named there is now a declared query argument. The three update-by-custom-field tools also take the `X-Unique-Identifier-Key`, `X-Unique-Identifier-Value` and `X-Upsert` headers that select the record.

## Where the live API differs from Zoho's spec

Read-only checks against a live organization found two operations that do not work as documented:

- `list_bank_account_match_filters` fails unless it is given an `account_id` query parameter, which the spec omits. The tool takes `account_id` as a required argument.
- `get_employee` (`GET /employees/{employee_id}`) is rejected with HTTP 405. It is left out, so `purchase-ledger` has 22 tools instead of the checklist's 23. Use `list_employees`. The checklist still marks it `Yes`.

`get_bank_transaction` only accepts banking-native transactions such as transfers, card payments, owner drawings and refunds. Expenses and journals that appear in bank transaction lists are read through their own modules. This is how Zoho works, not a defect.

## The controller cannot change transaction locks

Period locks protect closed periods, so the controller role can read lock status but not lock or unlock. All its lock tools are GET requests.

## Safety hints on tools

Read tools are marked read-only and delete tools are marked destructive, so MCP clients can ask before running them. Other writes carry no destructive hint either way, because Zoho labels state changes such as voiding an invoice as creates and the label cannot be trusted to mean harmless.

## One refresh token per server

Each server should run with its own refresh token, generated with only that server's scopes. Zoho enforces the scopes: a server's token is refused by modules outside them. One combined token works but gives every server access to everything.

## Data centers

The server supports the `com`, `eu`, `in`, `com.au`, `jp`, `ca`, `sa` and `ae` data centers. Canada's accounts host is `accounts.zohocloud.ca`, not the `accounts.zoho.<dc>` pattern the others follow. China (`com.cn`) is not supported because its accounts host could not be confirmed.

## Credentials stay out of URLs

The refresh token and client secret are sent in the POST body of the token request, never as query parameters, so they do not appear in proxy or server logs.

## Argument checking

The specs' types are too loose to validate argument values fully. The server checks that required arguments are present, so a call never goes out with an unfilled path, and rejects arguments a tool does not declare, so a misspelled filter cannot silently return unfiltered results. Value errors are left to Zoho, whose message comes back as the tool error.

## File uploads are confined to one directory

Tools that upload a file read it from the local disk and send it to Zoho, and `email_invoice` and `email_credit_note` can send it on to any address. OAuth scopes do not limit what the server can read, so file arguments are resolved, symlinks included, and refused unless they fall inside `ZOHO_UPLOAD_DIR`. Uploads are disabled when it is not set.

## What has been verified

Every read tool that needs no arguments, and reads by ID for the main record types, were run against a live organization on all six servers. Writes have been tested only against a mocked API. In particular, tools that upload a file together with a JSON body (`create_expense`, `update_expense`, `email_invoice`, `email_credit_note`) send the body as a `JSONString` form field, following Zoho's documented pattern, and this is untested live.
