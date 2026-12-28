-- GrokTrade AI Phase 1 schema foundation.
-- Public market snapshots only; no orders or account balances are created here.

create table if not exists public.market_snapshots (
  id bigint generated always as identity primary key,
  provider text not null default 'coingecko',
  coin_id text not null,
  symbol text not null,
  name text not null,
  rank integer,
  price_usd numeric,
  market_cap_usd numeric,
  volume_24h_usd numeric,
  change_24h_pct numeric,
  provider_updated_at timestamptz,
  collected_at timestamptz not null default now()
);

create index if not exists market_snapshots_coin_collected_idx
  on public.market_snapshots (coin_id, collected_at desc);

create index if not exists market_snapshots_collected_idx
  on public.market_snapshots (collected_at desc);

alter table public.market_snapshots enable row level security;

-- Public market data can be read by dashboard clients.
drop policy if exists "Public can read market snapshots" on public.market_snapshots;
create policy "Public can read market snapshots"
  on public.market_snapshots for select
  using (true);

grant select on public.market_snapshots to anon, authenticated;

-- No anonymous insert/update/delete policy is intentionally provided.
-- Future backend persistence must use a server-side service role key.
