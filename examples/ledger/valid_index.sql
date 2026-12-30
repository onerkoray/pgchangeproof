SELECT EXISTS (SELECT FROM pg_index WHERE indexrelid=to_regclass('public.orders_by_account') AND indisvalid AND indisready)
