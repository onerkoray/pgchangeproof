# Rehearse your first migration

The orders table has rows with missing memos. Adding a required field before repairing those rows causes PostgreSQL to reject the change. Compare the two recorded runs in the [interactive demo](#demo).

## 1. Inspect the change

Choose **Constraint first** and replay the steps. The first statement fails with SQLSTATE 23502. PostgreSQL rolls the transaction back. No later statement runs.

```sql
ALTER TABLE public.orders ALTER COLUMN memo SET NOT NULL;
```

## 2. Change the order

Choose **Backfill first**. The update assigns a synthetic value to each missing memo. Only then can the constraint be applied. This example illustrates ordering. Choose a business-approved value and assess lock time before using a backfill in a real system.

```sql
UPDATE public.orders SET memo = 'imported' WHERE memo IS NULL;
ALTER TABLE public.orders ALTER COLUMN memo SET NOT NULL;
```

## 3. Compare the gate

Set the risk limit to 24. All three passing receipts have a score of 25, so the stricter preview blocks them. At 25 the recorded pass stands. Raising the limit never turns a recorded failure into a pass.

## 4. Verify a receipt

From the extracted full package, use the [evidence explorer](#dashboard/verifier) to load evidence.pcpe and evidence.sig from the same directory, or run the following in a POSIX shell with a trusted executable. The included lab public key is for practice.

```sh
dir=qualification-recordings/docker18/accepted
bin/pgchangeproof inspect --bundle "$dir/evidence.pcpe" \
  --sha256 "$(cat "$dir/manifest.sha256")" \
  --sig "$dir/evidence.sig" --pubkey keys/evidence-2.4.0.json
```

See the [CLI reference](CLI.md) for exit codes and the [CI guide](CI.md) for the full merge check.
