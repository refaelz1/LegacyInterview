create table if not exists public.submissions (
    submission_id text primary key,
    submitted_at timestamptz not null,
    student_name text not null,
    auth_provider text,
    provider_user_id text,
    challenge_id text,
    repo_url text,
    target_file text,
    attempt_number integer not null default 1,
    hints_used integer not null default 0,
    llm_score integer,
    total_score integer,
    passed_tests integer,
    total_tests integer,
    submission_outcome text,
    payload jsonb not null,
    created_at timestamptz not null default now()
);

create index if not exists submissions_provider_user_id_idx
    on public.submissions (provider_user_id);
create index if not exists submissions_submitted_at_idx
    on public.submissions (submitted_at desc);
create index if not exists submissions_challenge_id_idx
    on public.submissions (challenge_id);

alter table public.submissions enable row level security;
revoke all on table public.submissions from anon, authenticated;
grant select, insert, update on table public.submissions to service_role;
