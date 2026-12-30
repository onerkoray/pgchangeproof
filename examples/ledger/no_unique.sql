SELECT NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid='public.accounts'::regclass AND conname='balances_unique')
