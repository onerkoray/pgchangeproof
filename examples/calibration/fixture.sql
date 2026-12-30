CREATE TABLE public.accounts(id integer PRIMARY KEY, balance bigint NOT NULL CHECK(balance >= 0));
INSERT INTO public.accounts SELECT i, i * 100 FROM generate_series(1,1000) i;
CREATE TABLE public.orders(id integer PRIMARY KEY, account_id integer NOT NULL REFERENCES public.accounts(id), memo text);
INSERT INTO public.orders SELECT i, 1+(i%1000), NULL FROM generate_series(1,10000) i;
ANALYZE;

CREATE TABLE public.probe_config(delay_s double precision NOT NULL);
INSERT INTO public.probe_config VALUES (0);
CREATE TABLE public.sample_meta(currency text, effective timestamptz);
INSERT INTO public.sample_meta VALUES ('EUR','2026-01-01 00:00:00+00');

-- A frequent key plus a long tail. The other keys retain ten orders each.
INSERT INTO public.orders SELECT i, 1, NULL FROM generate_series(10001,15000) i;
CREATE INDEX orders_by_account ON public.orders(account_id);
