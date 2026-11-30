# GitHub Pages deployment

The Pages workflow publishes only the compiled Angular frontend. Django, uploads,
the database, and account passwords are not published as site files.

Pages serves the app at `/system/` (the repository name), so the build uses that base path, and hash routing for refreshable URLs.
Set the repository Actions variable `PROLITHICA_API_ORIGIN` to the HTTPS origin
hosting Django (without `/api` or a trailing slash), then rerun the Pages workflow.
That backend must allow the Pages origin in its CORS configuration. Without an API
origin, the deployed login displays an explicit preview message and disables sign-in.

Local development keeps clean routes and the existing `/api` development proxy.
Run `node scripts/build-pages.mjs` from `frontend/` to reproduce the Pages build.

## Signing in as CEO on Render

Render has no terminal on the free plan, so the interactive `bootstrap_ceo` cannot
run there. Instead, every deploy runs `python manage.py bootstrap_ceo --from-env`,
which does nothing unless both of these secret environment variables are set on the
`prolithica-api` service:

- `PROLITHICA_CEO_EMAIL`: the CEO's sign-in email
- `PROLITHICA_CEO_PASSWORD`: a strong password (at least 8 characters, not a common one)

With both set, the next deploy creates the company's departments, roles and
permissions if they are missing (never demo people or records), then creates that CEO
account, or, if the email already has an account, resets its password and restores
full CEO access. The deploy log says which happened; the password is never printed.

**Afterwards, delete `PROLITHICA_CEO_PASSWORD`** from Render. While it is set, every
deploy resets the CEO password to it.

## Database (Supabase)

The API uses a Supabase Postgres database (Render's free databases expire after
30 days). In Supabase, open **Connect**, choose **Session pooler**, and copy the
URI. Render has no IPv6, so do not use the direct connection, and Django should not
use the transaction pooler. Set it on Render as `DATABASE_URL`, adding
`?sslmode=require`:

    postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require

URL-encode special characters in the password (`@` → `%40`, `#` → `%23`, `/` → `%2F`,
`:` → `%3A`). Deploying runs `migrate`, which creates every table.
