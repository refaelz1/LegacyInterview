# Supabase Submission Storage Setup

Supabase stores complete submission records. The app keeps its local JSON copy and may continue writing the optional Google Sheets summary. New submissions are no longer sent to the Git backup repository.

## 1. Create a free project

1. Create an account at https://supabase.com and choose **Start your project**.
2. Create an organization and a project on the **Free** plan.
3. Choose a strong database password and save it in your password manager. The app does not need this password.
4. Wait for the database to finish provisioning.

The current Free plan includes 500 MB of database space and may pause a project after one week with no activity. Pricing and limits can change; confirm them in the Supabase dashboard.

## 2. Create the table

1. Open the project dashboard and select **SQL Editor**.
2. Open `supabase_schema.sql` from this repository and copy its contents into a new SQL query.
3. Run the query. It creates the `public.submissions` table, adds the `review_report` column, backfills readable reports for existing rows, indexes fields used for search, enables RLS, and removes direct access for `anon` and `authenticated` roles. It is safe to run again; existing reports are not overwritten.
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

Do not send either value in chat. For local testing, add the same variable names to your local `.env`, which must remain untracked and private.

## 4. Verify

1. In the Supabase dashboard, open **Table Editor → submissions**.
4. Submit one new challenge in the app.
5. Confirm a row appears with the student, challenge, score, readable `review_report`, and complete `payload` JSON record.
6. Submit again and confirm each run appears as its own row.

Supabase failures leave the local JSON record intact and are reported in its `cloud.supabase` status. Git backup uploads are disabled; existing Git history is not deleted by this change. Google Sheets remains an optional summary destination.

## 5. Rotate previously exposed credentials

Credentials from the old configuration have been exposed and must be replaced before using this setup with real student data:

1. Revoke the OpenAI API key in the OpenAI dashboard and create a replacement.
2. Revoke the GitHub personal access token in GitHub settings. Remove the old token and repository URL from Hugging Face Space secrets after rotation.
3. Create a new Google service-account key in Google Cloud, replace the key in the Space secret, then delete the old key. If Google Sheets is no longer needed, remove its credentials and sheet ID from the Space instead.
4. Keep replacement values in Hugging Face Secrets or a local untracked `.env`; do not commit or share them.
