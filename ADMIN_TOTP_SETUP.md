# Admin TOTP setup

This guide configures Google Authenticator for the `/admin` login. The app verifies an RFC 6238 TOTP code against the Base32 seed mapped to the administrator's Telegram ID.

## 1. Get the Super Admin Telegram ID

Use your numeric Telegram user ID (for example, ask `@userinfobot`). This is the ID that the app bootstraps as Super Admin and the key used in the TOTP mapping.

## 2. Generate a new Base32 seed

On Linux, with OpenSSL and the GNU Coreutils `base32` command:

```bash
openssl rand 20 | base32 | tr -d '=\n'
```

This generates 20 cryptographically random bytes and encodes them as an unpadded Base32 seed. Keep the output private. Do not use an example or a seed that has been pasted into chat, committed, or otherwise exposed.

If `base32` is unavailable, Python can generate the same kind of seed:

```bash
python3 -c 'import secrets,base64; print(base64.b32encode(secrets.token_bytes(20)).decode().rstrip("="))'
```

## 3. Create and scan the Google Authenticator QR

Install `qrencode` if needed (for example, `sudo apt install qrencode` on Debian/Ubuntu). Replace `YOUR_EMAIL` and `YOUR_BASE32_SEED` with your account label and the seed you just generated, then run:

```bash
qrencode -t ascii 'otpauth://totp/SafariAdmin:YOUR_EMAIL?secret=YOUR_BASE32_SEED&issuer=SafariGameZone&algorithm=SHA1&digits=6&period=30'
```

The QR encodes an `otpauth://` provisioning URI. Scan the displayed QR in Google Authenticator using **Add a code → Scan a QR code**. The account label and issuer are just labels shown in the app; `secret` must be the exact Base32 seed generated above. Keep the terminal output private while the QR is visible.

For a different account label, URL-encode special characters in the URI path (for example, `@` as `%40`). Do not put shell single quotes inside the URI.

## 4. Configure GitHub Actions secrets

In the private repository, open **Settings → Secrets and variables → Actions → New repository secret**. Add or update these repository secrets:

| Secret name | Value |
| --- | --- |
| `SUPER_ADMIN_TELEGRAM_ID` | The numeric Telegram ID from step 1 |
| `ADMIN_TOTP_SECRETS` | `TELEGRAM_ID:BASE32_SEED` using that same ID and seed |

For example, the *shape* is `123456789:BASE32SEED`; use your own Telegram ID and generated seed. Do not copy that placeholder as a real credential. The deploy workflow writes both secrets into the server's `.env` file, so keep the names and values exact. The app expects the TOTP mapping as `ID:SEED`; multiple mappings are comma-separated (`ID1:SEED1,ID2:SEED2`).

The seed entered after `secret=` in the QR URI must exactly match the seed portion after the colon in `ADMIN_TOTP_SECRETS`. The ID must match `SUPER_ADMIN_TELEGRAM_ID` and the Telegram account used to open the admin panel.

## 5. Deploy and verify

Run the repository's normal GitHub Actions deployment after saving the secrets. Open `/admin` from the matching Telegram account and enter the current six-digit code shown by Google Authenticator. Codes rotate every 30 seconds. If login fails, check the Telegram ID, seed mapping, server time synchronization, and that the deployment picked up the updated GitHub secrets.

## Secret handling

Keep the Base32 seed only in your authenticator and the deployment secret store. A private GitHub repository still makes committed files available to repository collaborators and preserves them in Git history; do not commit actual seeds, provisioning URIs, QR images, or generated one-time codes. If a seed is exposed, generate a new one, enroll the replacement QR, update `ADMIN_TOTP_SECRETS`, and redeploy.
