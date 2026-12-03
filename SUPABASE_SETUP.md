# Supabase Submission Storage Setup

Supabase stores in-progress challenge attempts as well as complete submission records. The app keeps private local progress checkpoints and its local submission JSON copy, and may continue writing the optional Google Sheets summary. New submissions are no longer sent to the Git backup repository.

## 1. Create a free project

1. Create an account at https://supabase.com and choose **Start your project**.
2. Create an organization and a project on the **Free** plan.
3. Choose a strong database password and save it in your password manager. The app does not need this password.
4. Wait for the database to finish provisioning.

The current Free plan includes 500 MB of database space and may pause a project after one week with no activity. Pricing and limits can change; confirm them in the Supabase dashboard.

## 2. Apply the schema before deploying

These SQL files are applied manually in the Supabase **SQL Editor**; deploying the app does not run them. Back up an existing database and schedule a maintenance window: the main script changes constraints, functions, grants and existing rows. Test on a staging copy first, especially if the database has custom constraints or policies. Stop on any SQL error and resolve it before deploying; the scripts are repeatable for their expected schema, not a guarantee against incompatible manual changes.

1. For a new project or a full upgrade, run the complete `supabase_schema.sql` first. It creates or updates submissions, attempts, instructor rounds, quotas, reviews, feedback, course access, generation records and the private `challenge-rounds` bucket. It also contains the hint columns, backfill, and service-role-only `get_round_hint_state` and atomic `claim_round_hint` RPCs. There is no separate hints migration. The comprehension columns and feedback table are also already included.
2. `comprehension_migration.sql` and `feedback_migration.sql` are optional targeted upgrades for an existing compatible base schema, not replacements for the full script or its hint RPCs. If applying them separately, first ensure `challenge_rounds` and `submissions` exist, then run `comprehension_migration.sql`, followed by `feedback_migration.sql`; feedback references `submissions`. Running them after the full current schema is redundant but supported. Both use `IF NOT EXISTS` and reapply their table grants; they do not repair an incompatible existing column, constraint, table, or custom policy.
3. Check each query completed successfully and verify the objects and permissions below before deploying the matching backend and frontend. Restart/redeploy the Space after SQL and configuration are ready. The SQL files alone do not release application changes. Never put the server-only Supabase secret key in source code, Google Sheets, or browser code.

### Existing rounds and manual review

- When missing, `course_id` is added with `local`; assign legacy rounds, attempts and submissions to a real course only after verifying ownership. Align related rows before rerunning the main script's quota backfill. Do not guess or overwrite ambiguous records.
- Existing public rounds are converted to closed shared rounds by the schema upgrade. Their historical submissions are preserved, but participants cannot join those closed rounds; instructors can publish a new shared round. Global catalogs and public publishing are no longer available.
- Newly added round settings default to 5 hints, private visibility and 7 legacy quota units. The retained chat-message setting is not enforced as a chat limit. If `status` was absent, existing rounds receive `open`, while the default for new rows becomes `prepared`; existing settings and statuses are not generally overwritten. A legacy `published_by` may be null, so the app cannot identify a publisher for management. An administrator must verify ownership before any manual correction; the migration cannot infer it.
- The schema inserts missing quota rows for attempts with nonblank identities and matching round/course IDs, then raises each existing `hints_used` to at least the maximum recorded attempt count, capped at 5. Existing quota rows and limits are not reset, and missing or ambiguous attempt data cannot reconstruct historical usage. Review discrepancies and any manual corrections before reopening a round; do not lower counts or invent identities. A missing quota row causes the hint RPC to report `not_admitted`.
- Old rounds with both comprehension fields null remain `legacy`; personal submissions are `not_applicable`. The SQL migration does not generate assessment content; when an instructor publishes a new round, the server asks the configured LLM to generate its question and private model answer. A round with only one field populated is incomplete and causes a storage error. Prefer a new round for new comprehension content; do not silently rewrite old assessments or grades.

### Security and exports

RLS is enabled and direct table access for `anon` and `authenticated` is revoked; hint RPC execution is revoked from `public`, `anon`, and `authenticated` and granted to `service_role`. Check for pre-existing custom grants and policies separately. The app enforces course, student and instructor authorization using its server-only secret, which bypasses RLS; never expose it to clients. Keep the bucket private and protect database backups, local checkpoints, submissions and `review_report`: these can contain private code, expected fixes, chat and student data.

New instructor rounds generate a short comprehension question and private model answer from the original and buggy function sources at publish time; instructors do not enter these fields manually. If LLM generation fails or returns invalid data, the round is not published. The model answer stays in protected round metadata, not the student response, CSV or round manifest; it is sent to the configured LLM provider for grading after application redaction. Restrict provider access and apply appropriate data-handling rules. Secret tests and challenge artifacts are also protected, not student downloads or CSV content.

Feedback is stored in `submission_instructor_feedback`, one row per submission. The application allows the round publisher and course administrators to manage shared-round feedback, and students to read their own. CSV export is restricted to the publisher or course administrator and includes stored submissions and unsubmitted attempts, student identifiers, timing, scores, public test-run history and the latest public test result, comprehension answers/grades, diffs, self-assessments, reflections and feedback. It also includes attempt chat and hint logs and submission-time snapshots. Chat can contain PII: protect exported files with appropriate access controls, secure storage and retention rules. The CSV excludes model answers, secret test code, challenge artifacts and private payloads. Spreadsheet-formula protection is applied, but free text may still contain sensitive information. Historical public test runs contain only the summaries stored at the time; detailed output is retained only for the latest run. Exports are paginated, not transactional snapshots; avoid exporting while data changes when consistency matters.

## 3. Add the project secrets to the Space

In Supabase, open **Project Settings → API Keys** and copy:

- The project URL.
- A **Secret key** beginning with `sb_secret_` (not the publishable key).

Then, in Hugging Face:

1. Open the `legacy-code-challenge` Space.
2. Select **Settings → Variables and secrets**.
3. Add `SUPABASE_URL` as a variable, with the project URL as its value.
4. Add `SUPABASE_SECRET_KEY` as a secret, with the `sb_secret_...` value.
5. Save the settings and wait for the Space to restart.

6. Add `COURSE_ID` as a stable course identifier. `COURSE_APPROVED_REPOSITORIES` is optional and only prefills suggested repository URLs in the UI; it does not restrict instructors. Configure HF/Google OAuth client credentials and callback URLs as required by each provider; neither provider requires an organization or email membership allowlist for student sign-in.
7. For initial administrator access, keep `COURSE_INSTRUCTOR_IDENTITIES` as a **Secret** containing comma-separated `provider:OIDC-subject` entries. These legacy grants act as administrators during migration. Do not use email addresses or send subject IDs to chat.
8. Once the schema is applied, authenticated students can request instructor access from the app. Existing administrators review requests in the Instructor requests panel. Approval is stored in `course_memberships` and takes effect on the user's next access refresh without editing Space settings or restarting. Keep the initial administrator grant until a database membership for the admin has been explicitly seeded and verified.

Only instructors and administrators can create challenges and publish/open/close shared rounds from a valid public GitHub repository. Students can join open rounds using a share code or link and cannot create or publish challenges. The server validates the URL and requires HTTPS; this is not a hardened hostile-code sandbox.

When a missing `course_id` column is added, existing rows receive `local`. Before using course history or dashboards, backfill legacy rows only after verifying which course owns them; do not assign ambiguous rows to a course by guess.

Do not send either value in chat. For local testing, add the same variable names to your local `.env`, which must remain untracked and private.

## 4. Verify

1. In **Table Editor**, confirm `submissions`, `submission_instructor_feedback`, `challenge_attempts`, `challenge_rounds`, `round_student_quotas`, `round_quota_operations`, `submission_score_reviews`, `course_memberships`, `course_access_requests`, and `personal_challenge_generations` exist. Check the comprehension columns, `challenge_rounds.hints_per_student`, and `round_student_quotas.hints_used`; confirm both hint RPCs exist with the grants above.
2. In **Storage**, confirm the `challenge-rounds` bucket exists and is private.
3. As an instructor, create a challenge from a valid public GitHub repository, set the hint limit (0-5, default 5), then publish a shared round. Confirm the server generates its comprehension question and private model answer and the round is `prepared` with the correct `course_id` and `published_by`; then open it explicitly. Only prepared rounds can have settings edited.
4. Confirm a ZIP object appears in `challenge-rounds/rounds/` and that the bucket is not public.
5. Join with the code from any authenticated HF or Google session on the same deployment/course. A user may join a given round only once; a repeat join is rejected, while each distinct user receives a separate workspace. Close the round and confirm later joins are rejected.
6. In an open round, confirm each delivered hint requires consent and increments the persisted hint count, that the configured hint cap is enforced, and that resuming retains it. Exercise chat separately; do not treat chat messages, hints and internal quota units as interchangeable.
7. Submit one challenge and confirm a row appears in `submissions` with the student, score, readable `review_report`, workspace/course/round links, and complete private payload JSON record.
8. Start another challenge without submitting it. Confirm a row already exists in `challenge_attempts` with `status=in_progress` and the correct course ID. Send a chat message, approve a hint, save an edit, and run public tests. The same row should update with progress before any score exists.
9. Sign in as a regular student and confirm challenge creation and publishing are rejected, but joining an open shared round by code works. Submit an instructor access request, approve it as an administrator, then refresh the user's access and confirm instructor tools and shared-round publishing work without restarting the Space.
10. Submit an answer to the new round's comprehension question with a configured model, verify its persisted 0-2 grade and that the student response never includes the model answer. Check an older round returns `legacy`. Have the publisher save feedback, verify its owner can read it and another student/instructor cannot, and verify an administrator can access it.
11. Export the round CSV as its publisher or an administrator; check submitted and unfinished attempts, chat and hints, public test history, feedback, comprehension fields, and formula-like text. Confirm unauthorized users are denied and no model answer or secret test content appears. Use synthetic data for these checks.

For offline regression tests, from the project root in a configured Python environment run:

```powershell
py -m pytest -q test_supabase_challenge_rounds.py test_supabase_comprehension.py test_supabase_history.py backend/test_api.py -k "round or hint or comprehension or feedback or export"
```

These tests use mocks and do not establish that the SQL was applied, that deployed grants or Storage policies are safe, or that a live provider works. The dashboard and end-to-end checks above require a separately authorized staging deployment; do not run them against real students without appropriate approval.

Supabase failures leave the local JSON record intact and are reported in its `cloud.supabase` status. Git backup uploads are disabled; existing Git history is not deleted by this change. Google Sheets remains an optional summary destination.

Each completed challenge creation, chat turn (including confirmation, cancellation, and thanks), file save/reset, public test run, submission, and reflection writes a private atomic `progress.json` checkpoint and attempts a synchronous cloud upsert. If cloud sync fails, the UI shows a warning and the next checkpoint retries the latest full state. There is no background retry while the participant is idle. Unsaved editor keystrokes are not checkpointed. Checkpoints contain no API keys, OAuth tokens, or session cookies; they remain outside student-visible files. Saving progress does not yet automatically restore a login session after a server restart.

The score summary includes the actual hints delivered, not confirmation questions or courtesy replies. Each new debugging hint requires separate consent before delivery and charging. Older finalized results may lack hint details; they are not labelled as having used zero hints when a penalty was charged.

Shared challenge rounds are stored as ZIP bundles in the private `challenge-rounds` bucket, with their share code, storage path, and integrity hashes in `public.challenge_rounds`. The application server accesses both using the server-only Supabase secret. On join, the server downloads and verifies the bundle, then caches it locally; students never receive the storage credentials or secret test files.

## 5. Reset project data

**Destructive and irreversible:** `reset_project_data.sql` empties all existing application tables across every course in this Supabase project, including submissions, feedback, attempts, rounds, instructor memberships, access requests and prompt-learning history. It preserves table definitions and does not use `CASCADE`; unexpected foreign-key dependencies cause the transaction to fail instead of deleting other tables. It does not delete Supabase Auth users, Storage objects, local workspaces, backups, Google Sheets or Git history.

1. Stop the deployed and local applications so active sessions cannot write data back. Back up or export any data you need, and make sure this is the intended Supabase project. Prefer a separate test project when possible.
2. Verify an initial administrator is configured in `COURSE_INSTRUCTOR_IDENTITIES`; resetting memberships otherwise removes database-granted instructor/admin access.
3. In Supabase SQL Editor, run `reset_project_data.sql` deliberately. Do not run it if you need to preserve any course data. If it errors, stop and investigate rather than adding `CASCADE`.
4. In Supabase Storage, delete the objects in the `challenge-rounds` bucket using the Storage UI or API, not SQL against Storage metadata. Review local `workspaces` and `submissions_backup` separately; the reset does not touch them. Restart the app only after reviewing those copies, as old sessions or local progress can repopulate cloud data.
5. Run the current `supabase_schema.sql` to restore default prompt rules and apply the updated schema, then deploy the updated app. Regrant instructor access as needed and verify the flows above with synthetic data.

## 6. Rotate previously exposed credentials

Credentials from the old configuration have been exposed and must be replaced before using this setup with real student data:

1. Revoke the OpenAI API key in the OpenAI dashboard and create a replacement.
2. Revoke the GitHub personal access token in GitHub settings. Remove the old token and repository URL from Hugging Face Space secrets after rotation.
3. Create a new Google service-account key in Google Cloud, replace the key in the Space secret, then delete the old key. If Google Sheets is no longer needed, remove its credentials and sheet ID from the Space instead.
4. Keep replacement values in Hugging Face Secrets or a local untracked `.env`; do not commit or share them.
