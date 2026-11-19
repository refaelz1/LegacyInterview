# Supabase Submission Storage Setup

Supabase stores in-progress challenge attempts as well as complete submission records. The app keeps private local progress checkpoints and its local submission JSON copy, and may continue writing the optional Google Sheets summary. New submissions are no longer sent to the Git backup repository.

## 1. Create a free project

1. Create an account at https://supabase.com and choose **Start your project**.
2. Create an organization and a project on the **Free** plan.
3. Choose a strong database password and save it in your password manager. The app does not need this password.
4. Wait for the database to finish provisioning.

The current Free plan includes 500 MB of database space and may pause a project after one week with no activity. Pricing and limits can change; confirm them in the Supabase dashboard.

## 2. Create the table

1. Open the project dashboard and select **SQL Editor**.
2. Open `supabase_schema.sql` from this repository and copy its contents into a new SQL query.
3. Run the query. In addition to submissions, attempts, rounds, quotas, and advisory-review records, it creates `course_memberships`, `course_access_requests`, and `personal_challenge_generations`; adds server-only RPCs for approving instructor requests and enforcing personal-generation limits; and creates a private `challenge-rounds` Storage bucket. Shared rounds store `chat_messages_per_student` (default 5); `timer_minutes = 0` means no countdown. It enables RLS and removes direct access for `anon` and `authenticated` roles. Rerun the complete script after schema changes; it is designed to be idempotent. Local PostgreSQL 16 smoke tests passed, but that does not verify the live project.
4. The app uses a server-only Supabase secret key. Never put that key in source code, Google Sheets, or browser code.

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

In course mode, authenticated users can create up to three **private** personal challenges per database day from any public GitHub repository. The server validates the URL and requires HTTPS; this is not a hardened hostile-code sandbox. Instructors and administrators can publish/open/close shared rounds from any valid public GitHub repository. Students can only join open rounds and cannot publish or manage them.

Existing rows receive `course_id='local'` when upgrading. Before using course history or dashboards, backfill legacy rows only after verifying which course owns them; do not assign ambiguous rows to a course by guess.

Do not send either value in chat. For local testing, add the same variable names to your local `.env`, which must remain untracked and private.

## 4. Verify

1. In **Table Editor**, confirm `submissions`, `challenge_attempts`, `challenge_rounds`, `round_student_quotas`, `round_quota_operations`, `submission_score_reviews`, `course_memberships`, `course_access_requests`, and `personal_challenge_generations` exist.
2. In **Storage**, confirm the `challenge-rounds` bucket exists and is private.
3. As an instructor, create a challenge from any valid public GitHub repository, choose an LLM cap from 0 to 100 units per student (default 20), and select **Publish round**. Confirm the row is `prepared`, includes `course_id`, `published_by`, and the selected quota, then open it explicitly. The cap is frozen for the round.
4. Confirm a ZIP object appears in `challenge-rounds/rounds/` and that the bucket is not public.
5. Join with the code from any authenticated HF or Google session on the same deployment/course. A user may join a given round only once; a repeat join is rejected, while each distinct user receives a separate workspace. Close the round and confirm later joins are rejected.
6. In an open round, send a chat/hint request and confirm one quota unit is recorded. Submit with a model key and confirm automatic LLM grading reserves two units and updates `total_score`. Submit without a key and confirm deterministic grading uses no units; after connecting a key, request grading and confirm the official score is updated.
7. Submit one challenge and confirm a row appears in `submissions` with the student, score, readable `review_report`, workspace/course/round links, and complete private payload JSON record.
8. Start another challenge without submitting it. Confirm a row already exists in `challenge_attempts` with `status=in_progress` and the correct course ID. Send a chat message, approve a hint, save an edit, and run public tests. The same row should update with progress before any score exists.
9. Sign in as a regular student, enter any public GitHub URL, create a private challenge, and confirm a fourth generation that day is rejected. Confirm the student cannot publish a shared round. Submit an instructor access request, approve it as an administrator, then refresh the user's access and confirm instructor tools and shared-round publishing work without restarting the Space.

Supabase failures leave the local JSON record intact and are reported in its `cloud.supabase` status. Git backup uploads are disabled; existing Git history is not deleted by this change. Google Sheets remains an optional summary destination.

Each completed challenge creation, chat turn (including confirmation, cancellation, and thanks), file save/reset, public test run, submission, and reflection writes a private atomic `progress.json` checkpoint and attempts a synchronous cloud upsert. If cloud sync fails, the UI shows a warning and the next checkpoint retries the latest full state. There is no background retry while the participant is idle. Unsaved editor keystrokes are not checkpointed. Checkpoints contain no API keys, OAuth tokens, or session cookies; they remain outside student-visible files. Saving progress does not yet automatically restore a login session after a server restart.

The score summary includes the actual hints delivered, not confirmation questions or courtesy replies. Each new debugging hint requires separate consent before delivery and charging. Older finalized results may lack hint details; they are not labelled as having used zero hints when a penalty was charged.

Shared challenge rounds are stored as ZIP bundles in the private `challenge-rounds` bucket, with their share code, storage path, and integrity hashes in `public.challenge_rounds`. The application server accesses both using the server-only Supabase secret. On join, the server downloads and verifies the bundle, then caches it locally; students never receive the storage credentials or secret test files.

## 5. Rotate previously exposed credentials

Credentials from the old configuration have been exposed and must be replaced before using this setup with real student data:

1. Revoke the OpenAI API key in the OpenAI dashboard and create a replacement.
2. Revoke the GitHub personal access token in GitHub settings. Remove the old token and repository URL from Hugging Face Space secrets after rotation.
3. Create a new Google service-account key in Google Cloud, replace the key in the Space secret, then delete the old key. If Google Sheets is no longer needed, remove its credentials and sheet ID from the Space instead.
4. Keep replacement values in Hugging Face Secrets or a local untracked `.env`; do not commit or share them.
