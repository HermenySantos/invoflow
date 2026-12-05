# Account deletion

Eliminar conta, in Definições, permanently erases that account. Hiding one receipt is a different action: the receipt row stays, with `deleted_at` set, and the original file stays in storage. Deleting the account does not.

What the erase removes:

- Every document row for the account, including receipts that were only hidden in the app.
- The stored files whose keys start with the Clerk user id (`{clerk_user_id}/…`) in R2, or in the local mock folder. A key on one of the user's rows that does not start with that prefix is not deleted, so another account's file cannot be removed by mistake. The row is still removed.
- VAT-on-sales rows, e-Fatura subject and link rows, and audit-log rows for that user.
- The user row.
- The Clerk user, via `DELETE https://api.clerk.com/v1/users/{id}` with `CLERK_SECRET_KEY`. A 404 from Clerk counts as already gone. Demo sign-in (`AUTH_MOCK_MODE`) has no Clerk user, so that call is skipped.

Order: files first, then the database, then Clerk. If a file delete fails, the account is left as it was. If the database erase succeeds and the Clerk call fails, the documents and files are already gone and the response is 502; signing in and choosing Eliminar conta again retries the Clerk delete.

The button is gated in the browser by `NEXT_PUBLIC_ACCOUNT_DELETE`. The flow continues only when that value is the string `1`. Any other value, including unset, keeps Continuar disabled and shows that deletion is not available. The API itself is not behind that flag: `DELETE /api/account` runs for any signed-in user.

Next.js inlines `NEXT_PUBLIC_*` at build time. The production web image (`frontend/Dockerfile`) defaults the build arg to `1`, so a deploy that does not pass the arg still ships the enabled button. Production needs `NEXT_PUBLIC_ACCOUNT_DELETE=1`. Passing an empty value at build time turns the button off again. This repository's deploy workflow does not set the arg; the Dockerfile default supplies `1`.
