SELECT o.account_id::bigint FROM public.orders o CROSS JOIN public.probe_config c CROSS JOIN LATERAL pg_sleep(c.delay_s) WHERE o.id=$1
