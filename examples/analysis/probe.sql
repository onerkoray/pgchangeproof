SELECT id::bigint FROM public.accounts WHERE balance = ($1::integer)::bigint * 100
