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
3. Run the query. It creates `public.submissions`, `public.challenge_attempts`, `public.challenge_rounds`, per-student quota/operation tables, and separate advisory-review records; creates a private `challenge-rounds` Storage bucket; adds and backfills readable reports; adds course/history indexes; enables RLS; and removes direct access for `anon` and `authenticated` roles. The SQL has not been applied to the live project by this implementation session. Review it and run it only in the intended project.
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

6. Add `COURSE_ID` as a stable course identifier and `COURSE_APPROVED_REPOSITORIES` as comma-separated canonical GitHub repository URLs. Configure HF/Google OAuth client credentials and callback URLs as required by each provider; neither provider requires an organization or email membership allowlist for student sign-in.
7. Sign in to the Space using the account that should be an instructor. In the same browser, open `https://<your-space>.hf.space/api/session` and read `identity.provider` and `identity.user_id`. Add the pair as `provider:user_id` to `COURSE_INSTRUCTOR_IDENTITIES` (for example, `huggingface:<your-user-id>`). Store this allowlist as a **Secret**, not a public Variable. Multiple instructors are comma-separated. Do not send the subject ID to chat.
8. Save the settings, restart the Space, then sign out and back in. Open `/api/session` again and confirm it returns `"role":"instructor"`. If the role is still `student`, verify the exact provider/subject pair; OAuth membership is not the role check.

Existing rows receive `course_id='local'` when upgrading. Before using course history or dashboards, backfill legacy rows only after verifying which course owns them; do not assign ambiguous rows to a course by guess.

Do not send either value in chat. For local testing, add the same variable names to your local `.env`, which must remain untracked and private.

## 4. Verify

1. In **Table Editor**, confirm `submissions`, `challenge_attempts`, `challenge_rounds`, `round_student_quotas`, `round_quota_operations`, and `submission_score_reviews` exist.
2. In **Storage**, confirm the `challenge-rounds` bucket exists and is private.
3. As an allowlisted instructor, create a challenge from an approved repository, choose an LLM cap from 0 to 100 units per student (default 20), and select **Publish round**. Confirm the row is `prepared`, includes `course_id`, `published_by`, and the selected quota, then open it explicitly. The cap is frozen for the round.
4. Confirm a ZIP object appears in `challenge-rounds/rounds/` and that the bucket is not public.
5. Join with the code from any authenticated HF or Google session on the same deployment/course. The participant should receive a separate workspace for the same challenge. Close the round and confirm a later join is rejected.
6. In an open round, send a chat/hint request and confirm a quota operation is recorded. Confirm deterministic tests do not create quota operations; request an advisory review explicitly and confirm it costs two units and does not change `total_score`.
7. Submit one challenge and confirm a row appears in `submissions` with the student, score, readable `review_report`, workspace/course/round links, and complete private payload JSON record.
8. Start another challenge without submitting it. Confirm a row already exists in `challenge_attempts` with `status=in_progress` and the correct course ID. Send a chat message, approve a hint, save an edit, and run public tests. The same row should update with progress before any score exists.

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
