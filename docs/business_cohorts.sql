-- TEMPLATE ONLY: review with the owner of EACH Supabase project.
-- Populate from an authoritative deduplicated aggregate export; never copy PII.
-- No connection from Marketing Engine writes to this table.
begin;
create table if not exists public.altamira_marketing_cohorts_data (
 day date primary key, received integer not null check(received>=0),
 qualified integer not null check(qualified>=0 and qualified<=received),
 booked integer not null check(booked>=0 and booked<=qualified),
 customers integer not null check(customers>=0 and customers<=booked),
 ads_received integer, ads_qualified integer, ads_booked integer, ads_customers integer,
 coverage text not null check(coverage in ('complete','partial')),
 attribution text not null check(attribution in ('complete','unknown')),
 cohort text not null check(cohort in ('open','closed'))
);
alter table public.altamira_marketing_cohorts_data enable row level security;
revoke all on public.altamira_marketing_cohorts_data from anon, authenticated;
grant select on public.altamira_marketing_cohorts_data to authenticated;
-- DENY by default: only add SELECT policy after creating a dedicated ingestion user.
-- create policy altamira_reader on public.altamira_marketing_cohorts_data
-- for select to authenticated using (auth.uid() = '<DEDICATED_USER_UUID>'::uuid);
create or replace view public.altamira_marketing_cohorts_v1 with (security_invoker=true) as
 select day,received,qualified,booked,customers,ads_received,ads_qualified,ads_booked,ads_customers,coverage,attribution,cohort
 from public.altamira_marketing_cohorts_data;
revoke all on public.altamira_marketing_cohorts_v1 from anon, authenticated;
grant select on public.altamira_marketing_cohorts_v1 to authenticated;
commit;
