# Account deletion

Eliminar conta, in Definições, removes that account from the running database and from object storage. A `pg_dump` backup keeps erased rows for up to 30 days, and restoring that backup can bring the rows back. Hiding one receipt is a different action: the receipt row stays, with `deleted_at` set, and the original file stays in storage. Deleting the account does not.

What the erase removes:

- Every document row for the account, including receipts that were only hidden in the app.
- The stored files whose keys start with the Clerk user id (`{clerk_user_id}/…`) in R2, or in the local mock folder. A key on one of the user's rows that does not start with that prefix is not deleted, so another account's file cannot be removed by mistake. The row is still removed.
- VAT-on-sales rows, e-Fatura subject and link rows, and audit-log rows for that user.
- The user row.
- The Clerk user, via `DELETE https://api.clerk.com/v1/users/{id}` with `CLERK_SECRET_KEY`. A 404 from Clerk counts as already gone. Demo sign-in (`AUTH_MOCK_MODE`) has no Clerk user, so that call is skipped.

Order: one database transaction, then storage, then Clerk. The transaction writes a `deleted_accounts` row for the Clerk id and deletes the user's rows. Storage is deleted after that commit, by listing every object under the Clerk id prefix (`delete_prefix`), including a file that is not linked from a document row. If storage deletion fails, the rows are already gone and the response is 502 with "A eliminação ficou a meio. Tente novamente para terminar." That response does not say the account was left unchanged. Signing in and choosing Eliminar conta again finishes the files and, when needed, the Clerk delete. A Clerk failure after the files are gone is also 502; the same retry finishes the Clerk delete. Other routes, given the same token, return 410 and do not create a new empty user. In production the browser uploads straight to R2 with a presigned PUT. Any upload URL issued before the erase stays valid for up to 5 minutes, not only one whose upload has already started. A file that lands after the erase is not removed, and once the Clerk user is gone there is no sign-in that can run Eliminar conta again. Erase lists every object under the Clerk id prefix and deletes it, including one that was uploaded and never confirmed as a document, but only objects that exist at that moment. The API will not issue a new upload URL after the erase. A mock upload signed before the erase is refused.

The button is gated in the browser by `NEXT_PUBLIC_ACCOUNT_DELETE`. The flow continues only when that value is the string `1`. Any other value, including unset, keeps Continuar disabled and shows that deletion is not available. The API itself is not behind that flag: `DELETE /api/account` runs for any signed-in user.

Next.js inlines `NEXT_PUBLIC_*` at build time. The production web image (`frontend/Dockerfile`) defaults the build arg to `1`, so a deploy that does not pass the arg still ships the enabled button. Production needs `NEXT_PUBLIC_ACCOUNT_DELETE=1`. Passing an empty value at build time turns the button off again. This repository's deploy workflow does not set the arg; the Dockerfile default supplies `1`.
