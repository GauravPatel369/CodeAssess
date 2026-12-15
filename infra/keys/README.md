# JWT signing keys

Generated locally by `python scripts/generate_keys.py`. Never committed
(`*.pem` is git-ignored).

| File              | Who gets it                    |
| ----------------- | ------------------------------ |
| `jwt_private.pem` | the auth service only (signs)  |
| `jwt_public.pem`  | every service (verifies)       |
