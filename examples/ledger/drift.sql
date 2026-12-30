UPDATE public.accounts SET balance = CASE id WHEN 1 THEN 90 WHEN 2 THEN 210 END WHERE id IN (1,2)
