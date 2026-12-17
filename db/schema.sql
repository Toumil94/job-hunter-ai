-- =============================================================================
-- Job Hunter AI : base Supabase (Postgres, niveau gratuit)
-- À coller une fois dans Supabase > SQL Editor > New query > Run.
-- =============================================================================

create table if not exists jobs (
  id              text primary key,
  title           text not null,
  company         text,
  location        text,
  url             text,
  description     text,
  source          text,
  posted_at       text,
  salary          text,
  found_at        timestamptz default now(),
  language        text,
  score           int,
  analysis        jsonb default '{}'::jsonb,
  status          text not null default 'new',
  apply_url       text,
  ats             text,
  contact_email   text,
  cv_path         text,
  letter_path     text,
  letter_text     text,
  applied_at      timestamptz,
  last_contact_at timestamptz,
  followups       int default 0,
  next_action_at  timestamptz,
  notes           text,
  updated_at      timestamptz default now()
);

create index if not exists jobs_status_idx on jobs (status);
create index if not exists jobs_found_idx on jobs (found_at desc);

-- Journal de tout ce que font les agents (statuts, envois, réponses, erreurs)
create table if not exists events (
  id      bigserial primary key,
  job_id  text references jobs(id) on delete cascade,
  at      timestamptz default now(),
  kind    text not null,
  detail  jsonb default '{}'::jsonb
);
create index if not exists events_job_idx on events (job_id);

-- Interrupteurs pilotés depuis le dashboard (ex. paused = true)
create table if not exists settings (
  key   text primary key,
  value text
);
insert into settings (key, value) values ('paused', 'false') on conflict do nothing;

-- Sécurité : RLS activé sans politique = seule la clé service_role (agents + dashboard) a accès.
alter table jobs enable row level security;
alter table events enable row level security;
alter table settings enable row level security;

-- Stockage privé des CV, lettres et captures d'écran
insert into storage.buckets (id, name, public) values ('documents', 'documents', false)
on conflict (id) do nothing;

-- Vue pratique pour les statistiques
create or replace view funnel with (security_invoker = true) as
select status, count(*) as n from jobs group by status;
