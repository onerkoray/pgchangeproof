SELECT NOT EXISTS (SELECT FROM public.orders WHERE memo IS DISTINCT FROM 'imported')
  AND EXISTS (SELECT FROM information_schema.columns WHERE table_schema='public'
              AND table_name='orders' AND column_name='memo' AND is_nullable='NO');
