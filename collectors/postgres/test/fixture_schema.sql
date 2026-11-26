-- Fixture exercising the constructs the collector must flag. Test use only.
CREATE EXTENSION IF NOT EXISTS hstore;
CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS ltree;
CREATE SCHEMA app;
CREATE SCHEMA "Legacy";
CREATE TYPE app.mood AS ENUM ('sad','ok','happy');
CREATE TYPE app.price_range AS (lo numeric, hi numeric);
CREATE DOMAIN app.email AS text CHECK (VALUE ~ '@');
CREATE COLLATION app.nocase (provider = icu, locale = 'und-u-ks-level2', deterministic = false);
CREATE SEQUENCE app.order_seq CACHE 20;
CREATE TABLE app.customers (
  id serial PRIMARY KEY,
  email app.email NOT NULL,
  name citext,
  "DisplayName" text COLLATE app.nocase,
  tags text[],
  attrs hstore,
  doc json,
  docb jsonb,
  path ltree,
  balance money,
  mood app.mood,
  pr app.price_range,
  active_during tstzrange,
  location point,
  cidr_block cidr,
  raw xml,
  created_at timestamp(3) DEFAULT now(),
  fts tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(name::text,''))) STORED
);
CREATE INDEX ON app.customers USING gin (fts);
CREATE INDEX ON app.customers USING hash (email);
CREATE INDEX ON app.customers (lower(email));
CREATE INDEX ON app.customers (created_at);
CREATE INDEX ON app.customers (mood) WHERE mood = 'happy';
CREATE TABLE app.orders (
  order_id bigint DEFAULT nextval('app.order_seq'),
  customer_id int REFERENCES app.customers(id) DEFERRABLE INITIALLY DEFERRED,
  placed_at timestamptz NOT NULL DEFAULT now(),
  amount numeric(12,2),
  blob bytea,
  "user" text,
  CONSTRAINT positive CHECK (amount > 0),
  PRIMARY KEY (order_id, placed_at)
) PARTITION BY RANGE (placed_at);
CREATE TABLE app.orders_2025 PARTITION OF app.orders FOR VALUES FROM ('2025-01-01') TO ('2026-01-01');
CREATE TABLE app.orders_default PARTITION OF app.orders DEFAULT;
CREATE TABLE app.events (ts timestamptz PRIMARY KEY, payload jsonb);
CREATE TABLE app.log (msg text, at timestamptz);
CREATE TABLE app.log_uniq (k int NOT NULL, v text, UNIQUE (k));
CREATE UNLOGGED TABLE app.scratch (id int PRIMARY KEY);
CREATE TABLE app.ident (id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY, n int);
CREATE TABLE app.parent (id int PRIMARY KEY, kind text);
CREATE TABLE app.child (extra text) INHERITS (app.parent);
CREATE TABLE app.rooms (id int PRIMARY KEY, during tstzrange, EXCLUDE USING gist (during WITH &&));
CREATE TABLE app.hp (id int, v text) PARTITION BY HASH (id);
CREATE TABLE app.hp0 PARTITION OF app.hp FOR VALUES WITH (MODULUS 2, REMAINDER 0);
CREATE TABLE app.hp1 PARTITION OF app.hp FOR VALUES WITH (MODULUS 2, REMAINDER 1);
CREATE TABLE "Legacy"."Accounts" ("AcctId" int PRIMARY KEY, owner_id int REFERENCES app.customers(id));
ALTER TABLE app.customers ENABLE ROW LEVEL SECURITY;
CREATE POLICY own ON app.customers USING (true);
CREATE VIEW app.v_orders AS SELECT o.order_id, c.name FROM app.orders o JOIN app.customers c ON c.id = o.customer_id;
CREATE MATERIALIZED VIEW app.mv_totals AS SELECT customer_id, sum(amount) AS total FROM app.orders GROUP BY 1;
CREATE FUNCTION app.touch() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN NEW.placed_at := now(); RETURN NEW; END $$;
CREATE TRIGGER trg_touch BEFORE UPDATE ON app.orders_2025 FOR EACH ROW EXECUTE FUNCTION app.touch();
CREATE FUNCTION app.add(a int, b int) RETURNS int LANGUAGE sql IMMUTABLE AS $$ SELECT a + b $$;
CREATE PROCEDURE app.batch() LANGUAGE plpgsql AS $$ BEGIN INSERT INTO app.log VALUES ('x', now()); COMMIT; END $$;
CREATE RULE log_ins AS ON INSERT TO app.log DO ALSO NOTIFY log_channel;
CREATE ROLE collector_ro_test NOLOGIN;
GRANT SELECT (id, email) ON app.customers TO collector_ro_test;
INSERT INTO app.customers (email, name) SELECT 'u' || g || '@x.io', 'name' || g FROM generate_series(1, 500) g;
INSERT INTO app.orders (customer_id, placed_at, amount) SELECT (g % 500) + 1, '2025-06-01'::timestamptz + (g || ' minutes')::interval, g FROM generate_series(1, 2000) g;
UPDATE app.customers SET name = name || '!' ;
ANALYZE;
