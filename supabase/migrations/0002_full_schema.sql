-- GrokTrade AI full schema (paper trading + agents). Server-side writes only.

-- Profiles (optional auth bridge)
create table if not exists public.profiles (
  id uuid primary key default gen_random_uuid(),
  display_name text,
  created_at timestamptz not null default now()
);

create table if not exists public.trading_accounts (
  id uuid primary key default gen_random_uuid(),
  profile_id uuid references public.profiles(id),
  label text not null default 'paper',
  starting_balance numeric not null default 1000,
  balance_usdt numeric not null default 1000,
  currency text not null default 'USDT',
  is_paper boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.market_symbols (
  id text primary key,
  symbol text not null,
  name text not null,
  active boolean not null default true
);

create table if not exists public.market_candles (
  id bigint generated always as identity primary key,
  symbol text not null,
  timeframe text not null,
  open_time timestamptz not null,
  open numeric,
  high numeric,
  low numeric,
  close numeric,
  volume numeric,
  unique (symbol, timeframe, open_time)
);

create table if not exists public.agent_runs (
  id uuid primary key default gen_random_uuid(),
  agent_id text not null,
  status text not null,
  signal text,
  confidence numeric,
  explanation text,
  supporting jsonb,
  duration_ms numeric,
  symbol text,
  created_at timestamptz not null default now()
);

create table if not exists public.agent_signals (
  id uuid primary key default gen_random_uuid(),
  run_id uuid references public.agent_runs(id),
  agent_id text not null,
  signal text not null,
  confidence numeric,
  payload jsonb,
  created_at timestamptz not null default now()
);

create table if not exists public.aggregated_signals (
  id uuid primary key default gen_random_uuid(),
  signal text not null,
  score numeric,
  confidence numeric,
  explanation text,
  risk_veto boolean default false,
  contributing jsonb,
  symbol text,
  created_at timestamptz not null default now()
);

create table if not exists public.risk_checks (
  id uuid primary key default gen_random_uuid(),
  veto boolean not null,
  reasons jsonb,
  proposed_signal text,
  created_at timestamptz not null default now()
);

create table if not exists public.paper_orders (
  id uuid primary key default gen_random_uuid(),
  account_id uuid references public.trading_accounts(id),
  symbol text not null,
  side text not null,
  quantity numeric not null,
  requested_price numeric,
  fill_price numeric,
  fee numeric,
  status text not null,
  reason text,
  created_at timestamptz not null default now()
);

create table if not exists public.paper_fills (
  id uuid primary key default gen_random_uuid(),
  order_id uuid references public.paper_orders(id),
  fill_price numeric not null,
  quantity numeric not null,
  fee numeric,
  created_at timestamptz not null default now()
);

create table if not exists public.positions (
  id uuid primary key default gen_random_uuid(),
  account_id uuid references public.trading_accounts(id),
  symbol text not null,
  quantity numeric not null,
  avg_price numeric not null,
  opened_at timestamptz not null default now(),
  unique (account_id, symbol)
);

create table if not exists public.trade_history (
  id uuid primary key default gen_random_uuid(),
  account_id uuid references public.trading_accounts(id),
  symbol text not null,
  side text not null,
  quantity numeric not null,
  price numeric not null,
  pnl numeric,
  created_at timestamptz not null default now()
);

create table if not exists public.portfolio_snapshots (
  id bigint generated always as identity primary key,
  account_id uuid references public.trading_accounts(id),
  equity numeric,
  balance_usdt numeric,
  open_positions int,
  created_at timestamptz not null default now()
);

create table if not exists public.strategy_configs (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  config jsonb not null,
  created_at timestamptz not null default now()
);

create table if not exists public.backtest_runs (
  id uuid primary key default gen_random_uuid(),
  strategy_id uuid references public.strategy_configs(id),
  params jsonb,
  metrics jsonb,
  status text not null default 'pending',
  created_at timestamptz not null default now()
);

create table if not exists public.bot_events (
  id bigint generated always as identity primary key,
  level text not null default 'info',
  event_type text not null,
  message text,
  payload jsonb,
  created_at timestamptz not null default now()
);

-- Indexes
create index if not exists agent_runs_created_idx on public.agent_runs (created_at desc);
create index if not exists aggregated_signals_created_idx on public.aggregated_signals (created_at desc);
create index if not exists paper_orders_created_idx on public.paper_orders (created_at desc);
create index if not exists trade_history_created_idx on public.trade_history (created_at desc);

-- RLS: enable, no public write policies (service role only for writes)
alter table public.trading_accounts enable row level security;
alter table public.paper_orders enable row level security;
alter table public.positions enable row level security;
alter table public.trade_history enable row level security;
alter table public.agent_runs enable row level security;
alter table public.aggregated_signals enable row level security;
