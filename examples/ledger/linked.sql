SELECT count(*) = 10000 AND count(a.id) = 10000 FROM public.orders o LEFT JOIN public.accounts a ON a.id = o.account_id
