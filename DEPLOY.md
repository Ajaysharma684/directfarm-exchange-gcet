# Deploying DirectFarm Exchange (free: Render + TiDB Cloud)

GitHub Pages cannot run this app (it only hosts static files). The app needs a Python server and a
MySQL database. This guide uses two free services:

| Part | Service | Why |
|---|---|---|
| Web app | [Render](https://render.com) free web service | Runs Flask with gunicorn |
| Database | [TiDB Cloud](https://tidbcloud.com) free cluster | MySQL-compatible, so no code change |

Free-plan facts checked on 20 Dec 2026 (re-check before relying on them): Render free web services sleep
after 15 minutes without traffic and take about a minute to wake up, with 750 free instance hours per month.
Render's free database is PostgreSQL only (that is why MySQL comes from TiDB). TiDB Cloud's free quota is
5 GiB of row storage and 50 million Request Units per month. PythonAnywhere's free plan has no MySQL, and
Aiven's free MySQL plan is retired.

**Not tested on these hosts by the author of this guide.** If a step fails, see Troubleshooting at the end.

## 1. Create the database (TiDB Cloud)
1. Sign up at tidbcloud.com and create a free cluster (Starter / Serverless). Pick the region nearest you.
2. Open the cluster, click **Connect** and generate a password (menu wording may differ). Copy these now:
   host (like `gateway01.<region>.prod.aws.tidbcloud.com`), port (`4000`), user (like `abc123.root`), password.
3. Open **SQL Editor** and run:  `CREATE DATABASE IF NOT EXISTS farmer_market_db;`
   (The tables are created automatically on first start.)

## 2. Create the web service (Render)
1. Sign up at render.com and connect your GitHub account.
2. **New > Blueprint**, choose `Ajaysharma684/directfarm-exchange-gcet`. Render reads `render.yaml`.
3. Fill in the values it asks for:
   - `MYSQL_HOST`: the TiDB host from step 1
   - `MYSQL_USER`: the TiDB user (the full value, including the prefix and `.root`)
   - `MYSQL_PASSWORD`: the TiDB password
   - `ADMIN_EMAIL`: the email you will use to log in as admin
   - `ADMIN_PASSWORD`: a strong password (min 12 characters). Do NOT use the demo `admin123`.
4. Click **Apply**. The first build takes a few minutes. When the log shows `Database initialized.` and
   gunicorn starts, open the `https://directfarm-exchange-xxxx.onrender.com` URL Render shows.

Not using Blueprints? Create a **Web Service** manually with: Build `pip install -r requirements.txt`,
Start `flask --app app.py init-db && gunicorn app:app --workers 1 --threads 4 --timeout 60 --bind 0.0.0.0:$PORT`,
and add the same environment variables as in `render.yaml` (use any long random string for `SECRET_KEY`).

## 3. Check it works
1. Log in with your `ADMIN_EMAIL` / `ADMIN_PASSWORD`.
2. Demo accounts also exist: `farmer@farmmarket.com` / `farmer123` and `buyer@farmmarket.com` / `buyer123`.
   They are public knowledge (they are in the README), so **delete or change them** if you store anything real.
3. As the farmer add a listing, as the buyer order it, as admin check the dashboard and CSV export.

## 4. Password reset by email
Reset OTPs are emailed through Gmail SMTP when `SMTP_EMAIL` and `SMTP_PASSWORD` (a Gmail *app password*)
are set. If email can't be sent, the site now shows "not available" instead of printing the OTP on screen
(printing it would let anyone reset anyone's password). Render may restrict outbound SMTP on free services (I could not verify this),
so check Render's current docs: if email is blocked, the reset page simply stays unavailable on the free plan.
Only for a throw-away demo with no real accounts you can set `DEMO_SHOW_OTP=1`, which shows the OTP on screen.

## 5. Afterwards
- Put the live URL in the README and on your resume. Expect a one-minute wait when the site was asleep.
- GitHub Pages is optional now. To turn it off: repo **Settings > Pages**.
- The audit log (`directfarm_audit.log`) is written to the server's disk, which Render's free plan wipes on
  every deploy or restart. Treat it as temporary.
- Admin "orders" page loads every order at once (about 0.7 s with 3,000 orders in your own test), fine for a demo.

## Troubleshooting
| Symptom in Render logs | Fix |
|---|---|
| `Access denied for user` | Re-copy the full TiDB user (with the `xxxx.root` prefix) and password; no spaces. |
| `SSL` / `certificate verify failed` | Keep `MYSQL_SSL_CA=/etc/ssl/certs/ca-certificates.crt`. The TiDB **Connect** dialog also shows the CA path for your OS. |
| `Can't connect to MySQL server` / timeout | Check host and port `4000`; if your TiDB cluster has an IP allow-list, allow access from anywhere (Render's free service has no fixed IP). |
| `Unknown database 'farmer_market_db'` | Run the `CREATE DATABASE` statement in step 1.3. |
| `cryptography package is required` | Make sure `requirements.txt` includes `cryptography` (it does) and redeploy. |
| Site slow to open | The free service was asleep; wait about a minute. |
| Password reset says "not available" | Expected without working email, see section 4. |

## Run locally
See README. In short: create `.env` from `.env.example`, then `flask --app app.py init-db` and `python app.py`.
