CREATE TABLE public.accounts(id integer PRIMARY KEY, balance bigint NOT NULL);
INSERT INTO public.accounts SELECT n, n * 100 FROM generate_series(1,2000) AS n;
CREATE INDEX lookup_balance ON public.accounts(balance);
ANALYZE public.accounts;
