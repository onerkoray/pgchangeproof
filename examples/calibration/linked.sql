SELECT NOT EXISTS (SELECT FROM public.orders o LEFT JOIN public.accounts a ON a.id=o.account_id WHERE a.id IS NULL)
