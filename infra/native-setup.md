# Native setup (no Docker)

Use this if you'd rather not run containers. Everything below is free and open source.

## macOS (Homebrew)

```bash
brew install postgresql@17 mailpit uv
brew services start postgresql@17
brew services start mailpit          # SMTP on :1025, inbox on http://localhost:8025

# Create the app role and databases (uses values from your .env)
make env
source <(grep -E '^(POSTGRES_USER|POSTGRES_PASSWORD|POSTGRES_DB|TEST_POSTGRES_DB)=' .env)
psql postgres -c "CREATE ROLE $POSTGRES_USER LOGIN SUPERUSER PASSWORD '$POSTGRES_PASSWORD'"
psql postgres -c "CREATE DATABASE $POSTGRES_DB OWNER $POSTGRES_USER"
psql postgres -c "CREATE DATABASE $TEST_POSTGRES_DB OWNER $POSTGRES_USER"
```

`SUPERUSER` is only needed so migrations can `CREATE EXTENSION` (citext, btree_gist, cube,
earthdistance). In production, create the extensions once as an admin and drop SUPERUSER.

Then run the app with native services:

```bash
NATIVE=1 make dev
NATIVE=1 make backup-verify
```

Make sure `postgresql@17`'s `bin` directory is on your PATH so `pg_dump`/`pg_restore` match
the server version: `echo 'export PATH="/opt/homebrew/opt/postgresql@17/bin:$PATH"' >> ~/.zshrc`.

## Linux (Debian/Ubuntu)

```bash
sudo apt install postgresql postgresql-contrib    # contrib provides btree_gist, cube, earthdistance
# Mailpit: download the binary from https://github.com/axllent/mailpit/releases and run `mailpit`
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Create the role and databases as above (run `psql` as the `postgres` user:
`sudo -u postgres psql`), then `NATIVE=1 make dev`.

## Windows

Use WSL2 (Ubuntu) and follow the Linux steps.
