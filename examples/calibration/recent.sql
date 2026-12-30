SELECT sum(id)::bigint FROM (SELECT o.id FROM public.accounts a JOIN public.orders o ON a.id=o.account_id WHERE a.id=$1 ORDER BY o.id DESC LIMIT 3) q
