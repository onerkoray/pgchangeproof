SELECT NOT EXISTS (SELECT FROM information_schema.columns WHERE table_schema='public' AND table_name='orders' AND column_name='review_marker')
