-- Supabase / Postgres schema for listings table
create table if not exists listings (
  id serial primary key,
  external_id text unique,
  source_url text,
  price integer,
  city text,
  neighborhood text,
  street text,
  rooms numeric,
  floor integer,
  total_floors integer,
  sqm integer,
  description text,
  amenities jsonb,
  images jsonb,
  created_at timestamp with time zone default now()
);
