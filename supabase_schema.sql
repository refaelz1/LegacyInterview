create table if not exists public.submissions (
    submission_id text primary key,
    submitted_at timestamptz not null,
    student_name text not null,
    auth_provider text,
    provider_user_id text,
    course_id text not null default 'local',
    workspace_id text,
    challenge_id text,
    round_id uuid,
    repo_url text,
    target_file text,
    attempt_number integer not null default 1,
    hints_used integer not null default 0,
    llm_score integer,
    total_score integer,
    passed_tests integer,
    total_tests integer,
    submission_outcome text,
    review_report text,
    payload jsonb not null,
    created_at timestamptz not null default now()
);

alter table public.submissions
    add column if not exists review_report text;
alter table public.submissions
    add column if not exists round_id uuid;
alter table public.submissions
    add column if not exists workspace_id text;
alter table public.submissions add column if not exists course_id text not null default 'local';
alter table public.submissions add column if not exists comprehension_answer text;
alter table public.submissions add column if not exists comprehension_grade integer check (comprehension_grade between 0 and 2);
alter table public.submissions add column if not exists comprehension_graded_at timestamptz;

update public.submissions
set review_report = concat_ws(
        E'\n\n',
        'SUBMISSION REVIEW: ' || submission_id,
        'Student: ' || coalesce(payload #>> '{student,name}', student_name),
        coalesce(payload #>> '{student,auth_provider}', auth_provider, 'Unknown provider') || ': ' ||
            coalesce(payload #>> '{student,provider_user_id}', '(not provided)'),
        'Challenge: ' || coalesce(payload #>> '{challenge,challenge_id}', challenge_id, '(not provided)'),
        'Repository: ' || coalesce(payload #>> '{challenge,repo_url}', repo_url, '(not provided)'),
        'What was the bug:' || E'\n' || coalesce(payload #>> '{challenge,bug_description}', '(not provided)'),
        'Challenge summary:' || E'\n' || coalesce(payload #>> '{challenge,challenge_summary}', '(not provided)'),
        'Buggy code given to the student:' || E'\n' || coalesce(payload #>> '{challenge,buggy_code}', '(not provided)'),
        'Student changes (diff):' || E'\n' || coalesce(payload #>> '{submission,student_diff}', '(not provided)'),
        'Expected fix:' || E'\n' || coalesce(payload #>> '{challenge,expected_fixed_code}', '(not provided)'),
        'Test results:' || E'\n' || coalesce(jsonb_pretty(payload -> 'tests'), '(not provided)'),
        'Scoring:' || E'\n' || coalesce(jsonb_pretty(payload -> 'scoring'), '(not provided)'),
        'Chat history:' || E'\n' || coalesce(jsonb_pretty(payload #> '{submission,chat_history}'), '(not provided)')
)
where review_report is null
    and payload is not null;

create index if not exists submissions_provider_user_id_idx
    on public.submissions (provider_user_id);
create index if not exists submissions_submitted_at_idx
    on public.submissions (submitted_at desc);
create index if not exists submissions_challenge_id_idx
    on public.submissions (challenge_id);
create index if not exists submissions_workspace_idx
    on public.submissions (workspace_id, submitted_at desc);
create index if not exists submissions_course_round_idx
    on public.submissions (course_id, round_id, submitted_at desc);

alter table public.submissions enable row level security;
revoke all on table public.submissions from anon, authenticated;
grant select, insert, update on table public.submissions to service_role;

create table if not exists public.submission_instructor_feedback (
    submission_id text primary key references public.submissions(submission_id) on delete cascade,
    feedback text not null,
    updated_at timestamptz not null default now(),
    updated_by text not null
);
alter table public.submission_instructor_feedback enable row level security;
revoke all on table public.submission_instructor_feedback from anon, authenticated;
grant select, insert, update on table public.submission_instructor_feedback to service_role;

create table if not exists public.challenge_attempts (
    workspace_id text primary key,
    started_at timestamptz not null,
    updated_at timestamptz not null,
    auth_provider text,
    provider_user_id text,
    course_id text not null default 'local',
    student_name text not null,
    status text not null check (status in ('in_progress', 'submitted')),
    hints_used integer not null default 0,
    repo_url text,
    target_file text,
    round_id uuid,
    submission_count integer not null default 0,
    reflection_saved boolean not null default false,
    payload jsonb not null
);

alter table public.challenge_attempts add column if not exists repo_url text;
alter table public.challenge_attempts add column if not exists target_file text;
alter table public.challenge_attempts add column if not exists round_id uuid;
alter table public.challenge_attempts add column if not exists submission_count integer not null default 0;
alter table public.challenge_attempts add column if not exists reflection_saved boolean not null default false;
alter table public.challenge_attempts add column if not exists course_id text not null default 'local';

create index if not exists challenge_attempts_student_idx
    on public.challenge_attempts (auth_provider, provider_user_id, updated_at desc);
create index if not exists challenge_attempts_course_round_idx
    on public.challenge_attempts (course_id, round_id, updated_at desc);
create index if not exists submissions_student_history_idx
    on public.submissions (auth_provider, provider_user_id, submitted_at desc);
alter table public.challenge_attempts enable row level security;
revoke all on table public.challenge_attempts from anon, authenticated;
grant select, insert, update on table public.challenge_attempts to service_role;

create table if not exists public.challenge_rounds (
    round_id uuid primary key,
    course_id text not null default 'local',
    created_at timestamptz not null default now(),
    repo_url text not null,
    target_file text not null,
    artifact_hash text not null,
    tests_hash text not null,
    timer_minutes integer not null default 0 check (timer_minutes between 0 and 120),
    chat_messages_per_student integer not null default 5 check (chat_messages_per_student between 0 and 100),
    hints_per_student integer not null default 5 check (hints_per_student between 0 and 5),
    visibility text not null default 'private' check (visibility = 'private'),
    quota_units_per_student integer not null default 7 check (quota_units_per_student between 0 and 102),
    status text not null default 'prepared' check (status in ('prepared', 'open', 'closed')),
    published_by text,
    opened_by text,
    closed_by text,
    opened_at timestamptz,
    closed_at timestamptz,
    storage_path text not null unique
);

alter table public.challenge_rounds
    add column if not exists quota_units_per_student integer not null default 7 check (quota_units_per_student between 0 and 102);
alter table public.challenge_rounds alter column quota_units_per_student set default 7;
alter table public.challenge_rounds
    add column if not exists chat_messages_per_student integer not null default 5 check (chat_messages_per_student between 0 and 100);
alter table public.challenge_rounds
    add column if not exists hints_per_student integer not null default 5 check (hints_per_student between 0 and 5);
alter table public.challenge_rounds
    add column if not exists visibility text not null default 'private' check (visibility = 'private');
alter table public.challenge_rounds drop constraint if exists challenge_rounds_quota_units_per_student_check;
alter table public.challenge_rounds drop constraint if exists challenge_rounds_quota_units_per_student_cap_check;
alter table public.challenge_rounds
    add constraint challenge_rounds_quota_units_per_student_cap_check check (quota_units_per_student between 0 and 102);
alter table public.challenge_rounds
    add column if not exists status text not null default 'open' check (status in ('prepared', 'open', 'closed'));
alter table public.challenge_rounds alter column status set default 'prepared';
alter table public.challenge_rounds add column if not exists published_by text;
alter table public.challenge_rounds add column if not exists opened_by text;
alter table public.challenge_rounds add column if not exists closed_by text;
alter table public.challenge_rounds add column if not exists opened_at timestamptz;
alter table public.challenge_rounds add column if not exists closed_at timestamptz;
alter table public.challenge_rounds add column if not exists course_id text not null default 'local';
alter table public.challenge_rounds add column if not exists comprehension_question text;
alter table public.challenge_rounds add column if not exists comprehension_model_answer text;
alter table public.challenge_rounds drop constraint if exists challenge_rounds_visibility_check;
alter table public.challenge_rounds drop constraint if exists challenge_rounds_shared_only_check;
update public.challenge_rounds
set visibility = 'private', status = 'closed', closed_at = coalesce(closed_at, now())
where visibility = 'public';
alter table public.challenge_rounds
    add constraint challenge_rounds_shared_only_check check (visibility = 'private');
create index if not exists challenge_rounds_course_idx
    on public.challenge_rounds (course_id, created_at desc);

alter table public.challenge_rounds enable row level security;
revoke all on table public.challenge_rounds from anon, authenticated;
grant select, insert, update, delete on table public.challenge_rounds to service_role;

create table if not exists public.round_student_quotas (
    round_id uuid not null references public.challenge_rounds(round_id) on delete cascade,
    auth_provider text not null,
    provider_user_id text not null,
    units_limit integer not null check (units_limit between 0 and 102),
    units_used integer not null default 0 check (units_used >= 0),
    hints_used integer not null default 0 check (hints_used between 0 and 5),
    updated_at timestamptz not null default now(),
    primary key (round_id, auth_provider, provider_user_id),
    check (units_used <= units_limit)
);
create index if not exists round_student_quotas_student_idx
    on public.round_student_quotas (auth_provider, provider_user_id, updated_at desc);
alter table public.round_student_quotas
    add column if not exists hints_used integer not null default 0 check (hints_used between 0 and 5);
alter table public.round_student_quotas drop constraint if exists round_student_quotas_units_limit_check;
alter table public.round_student_quotas drop constraint if exists round_student_quotas_units_limit_cap_check;
alter table public.round_student_quotas
    add constraint round_student_quotas_units_limit_cap_check check (units_limit between 0 and 102);
alter table public.round_student_quotas enable row level security;
revoke all on table public.round_student_quotas from anon, authenticated;
grant select, insert, update on table public.round_student_quotas to service_role;

insert into public.round_student_quotas(round_id, auth_provider, provider_user_id, units_limit)
select distinct a.round_id, a.auth_provider, a.provider_user_id, r.quota_units_per_student
from public.challenge_attempts a
join public.challenge_rounds r on r.round_id = a.round_id and r.course_id = a.course_id
where a.round_id is not null
    and nullif(trim(a.auth_provider), '') is not null
    and nullif(trim(a.provider_user_id), '') is not null
on conflict (round_id, auth_provider, provider_user_id) do nothing;

update public.round_student_quotas q
set hints_used = greatest(q.hints_used, least(5, coalesce(a.hints_used, 0)))
from (
    select round_id, auth_provider, provider_user_id, max(hints_used) as hints_used
    from public.challenge_attempts
    where round_id is not null and auth_provider is not null and provider_user_id is not null
    group by round_id, auth_provider, provider_user_id
) a
where q.round_id = a.round_id and q.auth_provider = a.auth_provider and q.provider_user_id = a.provider_user_id;

create or replace function public.get_round_hint_state(p_round_id uuid, p_auth_provider text, p_provider_user_id text)
returns jsonb language sql security definer set search_path = public, pg_temp as $$
    select coalesce((
        select jsonb_build_object('found', true, 'hints_used', q.hints_used, 'hints_per_student', r.hints_per_student)
        from public.round_student_quotas q join public.challenge_rounds r on r.round_id = q.round_id
        where q.round_id = p_round_id and q.auth_provider = p_auth_provider and q.provider_user_id = p_provider_user_id
    ), jsonb_build_object('found', false));
$$;
revoke all on function public.get_round_hint_state(uuid, text, text) from public, anon, authenticated;
grant execute on function public.get_round_hint_state(uuid, text, text) to service_role;

create or replace function public.claim_round_hint(p_round_id uuid, p_auth_provider text, p_provider_user_id text)
returns jsonb language plpgsql security definer set search_path = public, pg_temp as $$
declare
    v_used integer;
    v_limit integer;
begin
    select q.hints_used, r.hints_per_student into v_used, v_limit
    from public.round_student_quotas q join public.challenge_rounds r on r.round_id = q.round_id
    where q.round_id = p_round_id and q.auth_provider = p_auth_provider and q.provider_user_id = p_provider_user_id
    for update of q;
    if not found then
        return jsonb_build_object('claimed', false, 'reason', 'not_admitted');
    end if;
    if v_used >= v_limit then
        return jsonb_build_object('claimed', false, 'reason', 'hints_exhausted', 'hints_used', v_used, 'hints_per_student', v_limit);
    end if;
    update public.round_student_quotas set hints_used = hints_used + 1, updated_at = now()
    where round_id = p_round_id and auth_provider = p_auth_provider and provider_user_id = p_provider_user_id;
    return jsonb_build_object('claimed', true, 'hints_used', v_used + 1, 'hints_per_student', v_limit);
end;
$$;
revoke all on function public.claim_round_hint(uuid, text, text) from public, anon, authenticated;
grant execute on function public.claim_round_hint(uuid, text, text) to service_role;

create table if not exists public.round_quota_operations (
    operation_id uuid primary key,
    round_id uuid not null,
    auth_provider text not null,
    provider_user_id text not null,
    operation_type text not null check (operation_type in ('chat', 'hint_generation', 'score_review')),
    units integer not null check (units > 0),
    created_at timestamptz not null default now(),
    foreign key (round_id, auth_provider, provider_user_id)
        references public.round_student_quotas(round_id, auth_provider, provider_user_id) on delete cascade
);
create index if not exists round_quota_operations_usage_idx
    on public.round_quota_operations (round_id, auth_provider, provider_user_id, created_at desc);
alter table public.round_quota_operations enable row level security;
revoke all on table public.round_quota_operations from anon, authenticated;
grant select, insert on table public.round_quota_operations to service_role;

create table if not exists public.submission_score_reviews (
    submission_id text primary key references public.submissions(submission_id) on delete cascade,
    auth_provider text not null,
    provider_user_id text not null,
    round_id uuid references public.challenge_rounds(round_id),
    operation_id uuid not null unique,
    status text not null check (status in ('processing', 'completed', 'failed')),
    units integer not null check (units in (0, 2)),
    llm_score integer check (llm_score between 0 and 100),
    explanation text,
    error_code text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
alter table public.submission_score_reviews enable row level security;
alter table public.submission_score_reviews drop constraint if exists submission_score_reviews_status_check;
alter table public.submission_score_reviews
    add constraint submission_score_reviews_status_check check (status in ('processing', 'completed', 'failed'));
alter table public.submission_score_reviews add column if not exists error_code text;
revoke all on table public.submission_score_reviews from anon, authenticated;
grant select, insert, update on table public.submission_score_reviews to service_role;

drop function if exists public.claim_public_challenge_submission(uuid, text, text, text);

create or replace function public.reserve_round_llm_quota(
    p_operation_id uuid,
    p_round_id uuid,
    p_auth_provider text,
    p_provider_user_id text,
    p_operation_type text,
    p_units integer
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_limit integer;
    v_used integer;
begin
    if p_units <= 0 or p_operation_type not in ('chat', 'hint_generation', 'score_review') then
        return jsonb_build_object('reserved', false, 'reason', 'invalid_operation');
    end if;

    select quota_units_per_student into v_limit
    from public.challenge_rounds
    where round_id = p_round_id and status = 'open'
    for update;
    if not found then
        return jsonb_build_object('reserved', false, 'reason', 'round_unavailable');
    end if;

    insert into public.round_student_quotas(round_id, auth_provider, provider_user_id, units_limit)
    values (p_round_id, p_auth_provider, p_provider_user_id, v_limit)
    on conflict (round_id, auth_provider, provider_user_id) do nothing;

    select units_limit, units_used into v_limit, v_used
    from public.round_student_quotas
    where round_id = p_round_id
      and auth_provider = p_auth_provider
      and provider_user_id = p_provider_user_id
    for update;

        if exists (select 1 from public.round_quota_operations where operation_id = p_operation_id) then
                return jsonb_build_object('reserved', false, 'reason', 'duplicate_operation', 'units_limit', v_limit, 'units_used', v_used);
        end if;

    if v_used + p_units > v_limit then
        return jsonb_build_object('reserved', false, 'reason', 'quota_exhausted', 'units_limit', v_limit, 'units_used', v_used);
    end if;

    update public.round_student_quotas
    set units_used = units_used + p_units, updated_at = now()
    where round_id = p_round_id
      and auth_provider = p_auth_provider
      and provider_user_id = p_provider_user_id;

    insert into public.round_quota_operations(operation_id, round_id, auth_provider, provider_user_id, operation_type, units)
    values (p_operation_id, p_round_id, p_auth_provider, p_provider_user_id, p_operation_type, p_units);

    return jsonb_build_object('reserved', true, 'units_limit', v_limit, 'units_used', v_used + p_units,
                              'units_remaining', v_limit - v_used - p_units);
end;
$$;

revoke all on function public.reserve_round_llm_quota(uuid, uuid, text, text, text, integer) from public, anon, authenticated;
grant execute on function public.reserve_round_llm_quota(uuid, uuid, text, text, text, integer) to service_role;

create or replace function public.claim_submission_score_review(
    p_submission_id text,
    p_auth_provider text,
    p_provider_user_id text,
    p_operation_id uuid
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_round_id uuid;
    v_round_status text;
    v_review public.submission_score_reviews%rowtype;
begin
    perform pg_advisory_xact_lock(hashtextextended(p_submission_id, 0));

    select round_id into v_round_id
    from public.submissions
    where submission_id = p_submission_id
      and auth_provider = p_auth_provider
      and provider_user_id = p_provider_user_id;
    if not found then
        return jsonb_build_object('claimed', false, 'reason', 'submission_not_found');
    end if;

    select * into v_review
    from public.submission_score_reviews
    where submission_id = p_submission_id;
    if found then
        return jsonb_build_object(
            'claimed', false,
            'status', v_review.status,
            'llm_score', v_review.llm_score,
            'explanation', v_review.explanation,
            'error_code', v_review.error_code,
            'units', v_review.units
        );
    end if;

    if v_round_id is not null then
        select status into v_round_status
        from public.challenge_rounds
        where round_id = v_round_id and course_id = (
            select course_id from public.submissions where submission_id = p_submission_id
        ) and status = 'open'
        for update;
        if not found then
            return jsonb_build_object('claimed', false, 'reason', 'round_unavailable');
        end if;
    end if;

    insert into public.submission_score_reviews(
        submission_id, auth_provider, provider_user_id, round_id,
        operation_id, status, units
    ) values (
        p_submission_id, p_auth_provider, p_provider_user_id, v_round_id,
        p_operation_id, 'processing', case when v_round_id is null then 0 else 2 end
    );
    return jsonb_build_object('claimed', true, 'status', 'processing', 'units', case when v_round_id is null then 0 else 2 end);
end;
$$;

create or replace function public.complete_submission_score_review(
    p_submission_id text,
    p_auth_provider text,
    p_provider_user_id text,
    p_score integer,
    p_explanation text
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_review public.submission_score_reviews%rowtype;
begin
    update public.submission_score_reviews
    set status = 'completed',
        llm_score = greatest(0, least(100, p_score)),
        explanation = left(coalesce(p_explanation, ''), 12000),
        updated_at = now()
    where submission_id = p_submission_id
      and auth_provider = p_auth_provider
      and provider_user_id = p_provider_user_id
      and status = 'processing';

    if found then
        return jsonb_build_object('completed', true);
    end if;
    select * into v_review from public.submission_score_reviews
    where submission_id = p_submission_id
      and auth_provider = p_auth_provider
      and provider_user_id = p_provider_user_id;
    if found and v_review.status = 'completed' then
        return jsonb_build_object('completed', true, 'already_completed', true);
    end if;
    return jsonb_build_object('completed', false, 'reason', 'review_not_claimed');
end;
$$;

revoke all on function public.claim_submission_score_review(text, text, text, uuid) from public, anon, authenticated;
grant execute on function public.claim_submission_score_review(text, text, text, uuid) to service_role;
revoke all on function public.complete_submission_score_review(text, text, text, integer, text) from public, anon, authenticated;
grant execute on function public.complete_submission_score_review(text, text, text, integer, text) to service_role;

create or replace function public.fail_submission_score_review(
        p_submission_id text,
        p_auth_provider text,
        p_provider_user_id text,
        p_error_code text
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
        update public.submission_score_reviews
        set status = 'failed', error_code = left(coalesce(p_error_code, 'provider_error'), 80), updated_at = now()
        where submission_id = p_submission_id
            and auth_provider = p_auth_provider
            and provider_user_id = p_provider_user_id
            and status = 'processing';
        return jsonb_build_object('failed', found);
end;
$$;
revoke all on function public.fail_submission_score_review(text, text, text, text) from public, anon, authenticated;
grant execute on function public.fail_submission_score_review(text, text, text, text) to service_role;

create or replace function public.transition_challenge_round(
    p_round_id uuid,
    p_course_id text,
    p_actor text,
    p_action text
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_status text;
    v_published_by text;
begin
    select status, published_by into v_status, v_published_by
    from public.challenge_rounds
    where round_id = p_round_id and course_id = p_course_id and visibility = 'private'
    for update;
    if not found then
        return jsonb_build_object('updated', false, 'reason', 'round_not_found');
    end if;
    if p_actor is null or p_actor = '' then
        return jsonb_build_object('updated', false, 'reason', 'invalid_actor');
    end if;
    if v_published_by is distinct from p_actor then
        return jsonb_build_object('updated', false, 'reason', 'not_publisher');
    end if;

    if p_action = 'open' and v_status = 'prepared' then
        update public.challenge_rounds
        set status = 'open', opened_at = coalesce(opened_at, now()), opened_by = p_actor
        where round_id = p_round_id;
    elsif p_action = 'close' and v_status in ('prepared', 'open') then
        update public.challenge_rounds
        set status = 'closed', closed_at = now(), closed_by = p_actor
        where round_id = p_round_id;
    else
        return jsonb_build_object('updated', false, 'reason', 'invalid_transition', 'status', v_status);
    end if;
    return jsonb_build_object('updated', true, 'status', case when p_action = 'open' then 'open' else 'closed' end);
end;
$$;
drop function if exists public.transition_challenge_round(uuid, text, text);
revoke all on function public.transition_challenge_round(uuid, text, text, text) from public, anon, authenticated;
grant execute on function public.transition_challenge_round(uuid, text, text, text) to service_role;

drop function if exists public.admit_challenge_round(uuid);
drop function if exists public.admit_challenge_round(uuid, text);
drop function if exists public.admit_challenge_round(uuid, text, text, text);
create or replace function public.admit_challenge_round(
    p_round_id uuid,
    p_course_id text,
    p_auth_provider text,
    p_provider_user_id text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_status text;
    v_units_limit integer;
    v_hints_limit integer;
    v_inserted integer;
begin
    if nullif(trim(p_auth_provider), '') is null or nullif(trim(p_provider_user_id), '') is null then
        return jsonb_build_object('admitted', false, 'reason', 'invalid_identity');
    end if;

    select status, quota_units_per_student, hints_per_student into v_status, v_units_limit, v_hints_limit
    from public.challenge_rounds
    where round_id = p_round_id and course_id = p_course_id and visibility = 'private'
    for update;
    if not found then
        return jsonb_build_object('admitted', false, 'reason', 'round_not_found');
    end if;
    if v_status <> 'open' then
        return jsonb_build_object('admitted', false, 'reason', 'round_not_open', 'status', v_status);
    end if;

    insert into public.round_student_quotas(round_id, auth_provider, provider_user_id, units_limit)
    values (p_round_id, trim(p_auth_provider), trim(p_provider_user_id), v_units_limit)
    on conflict (round_id, auth_provider, provider_user_id) do nothing;
    get diagnostics v_inserted = row_count;
    if v_inserted = 0 then
        return jsonb_build_object('admitted', false, 'reason', 'already_joined');
    end if;

    return jsonb_build_object('admitted', true, 'status', v_status, 'hints_per_student', v_hints_limit);
end;
$$;
revoke all on function public.admit_challenge_round(uuid, text, text, text) from public, anon, authenticated;
grant execute on function public.admit_challenge_round(uuid, text, text, text) to service_role;

insert into storage.buckets (id, name, public)
values ('challenge-rounds', 'challenge-rounds', false)
on conflict (id) do update set public = false;

create table if not exists public.course_memberships (
    course_id text not null,
    auth_provider text not null,
    provider_user_id text not null,
    role text not null check (role in ('admin', 'instructor')),
    granted_by text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (course_id, auth_provider, provider_user_id)
);
alter table public.course_memberships enable row level security;
revoke all on table public.course_memberships from public, anon, authenticated;
grant select, insert, update, delete on table public.course_memberships to service_role;

create table if not exists public.course_access_requests (
    request_id uuid primary key default gen_random_uuid(),
    course_id text not null,
    auth_provider text not null,
    provider_user_id text not null,
    display_name text not null,
    reason text not null default '',
    status text not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
    requested_at timestamptz not null default now(),
    reviewed_at timestamptz,
    reviewer_provider text,
    reviewer_user_id text
);
create unique index if not exists course_access_requests_one_pending_idx
    on public.course_access_requests (course_id, auth_provider, provider_user_id)
    where status = 'pending';
create index if not exists course_access_requests_queue_idx
    on public.course_access_requests (course_id, requested_at)
    where status = 'pending';
alter table public.course_access_requests enable row level security;
revoke all on table public.course_access_requests from public, anon, authenticated;
grant select, insert, update on table public.course_access_requests to service_role;

create or replace function public.request_course_instructor_access(
    p_course_id text,
    p_auth_provider text,
    p_provider_user_id text,
    p_display_name text,
    p_reason text
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_request public.course_access_requests%rowtype;
begin
    if coalesce(trim(p_course_id), '') = ''
       or coalesce(trim(p_auth_provider), '') = ''
       or coalesce(trim(p_provider_user_id), '') = ''
       or length(coalesce(p_reason, '')) > 1000 then
        return jsonb_build_object('created', false, 'reason', 'invalid_request');
    end if;

    perform pg_advisory_xact_lock(hashtextextended(
        p_course_id || ':' || p_auth_provider || ':' || p_provider_user_id, 0
    ));
    select * into v_request
    from public.course_access_requests
    where course_id = p_course_id
      and auth_provider = p_auth_provider
      and provider_user_id = p_provider_user_id
      and status = 'pending'
    order by requested_at desc
    limit 1;
    if found then
        return jsonb_build_object(
            'created', true, 'request_id', v_request.request_id,
            'status', v_request.status, 'existing', true
        );
    end if;

    insert into public.course_access_requests (
        course_id, auth_provider, provider_user_id, display_name, reason
    ) values (
        p_course_id, p_auth_provider, p_provider_user_id,
        left(coalesce(nullif(trim(p_display_name), ''), 'Student'), 120),
        coalesce(p_reason, '')
    ) returning * into v_request;
    return jsonb_build_object(
        'created', true, 'request_id', v_request.request_id,
        'status', v_request.status, 'existing', false
    );
end;
$$;
revoke all on function public.request_course_instructor_access(text, text, text, text, text) from public, anon, authenticated;
grant execute on function public.request_course_instructor_access(text, text, text, text, text) to service_role;

create or replace function public.review_course_access_request(
    p_request_id uuid,
    p_course_id text,
    p_reviewer_provider text,
    p_reviewer_user_id text,
    p_decision text
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_request public.course_access_requests%rowtype;
begin
    if p_decision not in ('approved', 'rejected')
       or coalesce(trim(p_reviewer_provider), '') = ''
       or coalesce(trim(p_reviewer_user_id), '') = '' then
        return jsonb_build_object('reviewed', false, 'reason', 'invalid_decision');
    end if;

    select * into v_request
    from public.course_access_requests
    where request_id = p_request_id and course_id = p_course_id
    for update;
    if not found then
        return jsonb_build_object('reviewed', false, 'reason', 'request_not_found');
    end if;
    if v_request.status <> 'pending' then
        return jsonb_build_object('reviewed', false, 'reason', 'already_reviewed', 'status', v_request.status);
    end if;

    if p_decision = 'approved' then
        insert into public.course_memberships (
            course_id, auth_provider, provider_user_id, role, granted_by
        ) values (
            p_course_id, v_request.auth_provider, v_request.provider_user_id,
            'instructor', p_reviewer_provider || ':' || p_reviewer_user_id
        )
        on conflict (course_id, auth_provider, provider_user_id) do update
        set role = case when public.course_memberships.role = 'admin' then 'admin' else 'instructor' end,
            granted_by = excluded.granted_by,
            updated_at = now();
    end if;

    update public.course_access_requests
    set status = p_decision,
        reviewed_at = now(),
        reviewer_provider = p_reviewer_provider,
        reviewer_user_id = p_reviewer_user_id
    where request_id = p_request_id;
    return jsonb_build_object('reviewed', true, 'status', p_decision);
end;
$$;
revoke all on function public.review_course_access_request(uuid, text, text, text, text) from public, anon, authenticated;
grant execute on function public.review_course_access_request(uuid, text, text, text, text) to service_role;

create table if not exists public.personal_challenge_generations (
    operation_id uuid primary key,
    course_id text not null,
    auth_provider text not null,
    provider_user_id text not null,
    created_at timestamptz not null default now()
);
create index if not exists personal_challenge_generations_usage_idx
    on public.personal_challenge_generations (course_id, auth_provider, provider_user_id, created_at desc);
alter table public.personal_challenge_generations enable row level security;
revoke all on table public.personal_challenge_generations from public, anon, authenticated;
grant select, insert on table public.personal_challenge_generations to service_role;

create or replace function public.reserve_personal_challenge_generation(
    p_operation_id uuid,
    p_course_id text,
    p_auth_provider text,
    p_provider_user_id text,
    p_daily_limit integer
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_used integer;
begin
    if coalesce(trim(p_course_id), '') = ''
       or coalesce(trim(p_auth_provider), '') = ''
       or coalesce(trim(p_provider_user_id), '') = ''
       or p_daily_limit not between 1 and 10 then
        return jsonb_build_object('reserved', false, 'reason', 'invalid_request');
    end if;

    perform pg_advisory_xact_lock(hashtextextended(
        p_course_id || ':' || p_auth_provider || ':' || p_provider_user_id || ':' || current_date::text, 0
    ));
    if exists (
        select 1 from public.personal_challenge_generations
        where operation_id = p_operation_id
    ) then
        return jsonb_build_object('reserved', true, 'reason', 'already_reserved');
    end if;

    select count(*) into v_used
    from public.personal_challenge_generations
    where course_id = p_course_id
      and auth_provider = p_auth_provider
      and provider_user_id = p_provider_user_id
      and created_at >= date_trunc('day', now());
    if v_used >= p_daily_limit then
        return jsonb_build_object('reserved', false, 'reason', 'daily_limit', 'daily_limit', p_daily_limit);
    end if;

    insert into public.personal_challenge_generations (
        operation_id, course_id, auth_provider, provider_user_id
    ) values (
        p_operation_id, p_course_id, p_auth_provider, p_provider_user_id
    );
    return jsonb_build_object('reserved', true, 'daily_limit', p_daily_limit, 'used_today', v_used + 1);
end;
$$;
revoke all on function public.reserve_personal_challenge_generation(uuid, text, text, text, integer) from public, anon, authenticated;
grant execute on function public.reserve_personal_challenge_generation(uuid, text, text, text, integer) to service_role;

create table if not exists public.challenge_generation_prompt_rules (
    prompt_key text not null check (prompt_key in ('function_selection', 'test_generation', 'bug_injection')),
    revision integer not null check (revision > 0),
    instructions text not null check (length(btrim(instructions)) between 1 and 6000),
    active boolean not null default false,
    updated_at timestamptz not null default now(),
    primary key (prompt_key, revision)
);
create unique index if not exists challenge_generation_prompt_one_active_idx
    on public.challenge_generation_prompt_rules (prompt_key) where active;
alter table public.challenge_generation_prompt_rules enable row level security;
revoke all on table public.challenge_generation_prompt_rules from public, anon, authenticated;
grant select, insert, update on table public.challenge_generation_prompt_rules to service_role;

insert into public.challenge_generation_prompt_rules(prompt_key, revision, instructions, active)
values
    ('function_selection', 1,
     'Select only exact module-level function names shown in the candidate list. Never invent or reuse a function name from another file.', true),
    ('test_generation', 1,
     'Return valid JSON only. Use distinct literal tuple arguments and include different input shapes, boundary cases, and cases that execute successfully on the original function.', true),
    ('bug_injection', 1,
     'Preserve the function name and signature. Keep the buggy function executable for every supplied test case, and make the intended logic defect observable without causing exceptions.', true)
on conflict do nothing;

create table if not exists public.challenge_generation_failures (
    failure_id uuid primary key default gen_random_uuid(),
    generation_id text not null,
    stage text not null,
    failure_code text not null,
    prompt_key text,
    prompt_revision integer,
    attempt_number integer not null default 1 check (attempt_number > 0),
    valid_test_count integer,
    total_test_count integer,
    error_detail text,
    created_at timestamptz not null default now()
);
create index if not exists challenge_generation_failures_stage_idx
    on public.challenge_generation_failures (stage, failure_code, created_at desc);
alter table public.challenge_generation_failures enable row level security;
revoke all on table public.challenge_generation_failures from public, anon, authenticated;
grant select, insert on table public.challenge_generation_failures to service_role;

create table if not exists public.challenge_generation_runs (
    generation_id text primary key,
    course_id text not null default 'local',
    source text not null check (source in ('personal', 'round')),
    github_url text,
    nesting_level integer,
    num_bugs integer,
    refactoring_enabled boolean,
    timer_minutes integer,
    status text not null check (status in ('running', 'completed', 'failed')),
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    duration_ms integer,
    error_type text,
    error_message text,
    progress_max integer not null default 0,
    metadata jsonb not null default '{}'::jsonb,
    updated_at timestamptz not null default now()
);
alter table public.challenge_generation_runs enable row level security;
revoke all on table public.challenge_generation_runs from public, anon, authenticated;
grant select, insert, update on table public.challenge_generation_runs to service_role;

create table if not exists public.challenge_generation_events (
    event_id uuid primary key default gen_random_uuid(),
    generation_id text not null,
    stage text not null,
    event_type text not null,
    progress integer,
    message text,
    payload jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);
create index if not exists challenge_generation_events_generation_idx
    on public.challenge_generation_events (generation_id, created_at desc);
alter table public.challenge_generation_events enable row level security;
revoke all on table public.challenge_generation_events from public, anon, authenticated;
grant select, insert on table public.challenge_generation_events to service_role;
