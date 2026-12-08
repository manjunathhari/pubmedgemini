# Setting up pubmedgemini on the VPS

For the owner. Do one step at a time. Each step is one command or one click.
No secret is ever written in this file. Type secrets only on the VPS or in
GitHub, never into chat.

Words in angle brackets are yours to fill in:

- `<APP_HOST>`: the web address you chose, for example `quick.example.org`
- `<VPS_ADDRESS>`: the VPS's IPv4 address
- `<VPS_USER>`: the user you log in to the VPS with
- `<GITHUB_USER>`: your GitHub user name

Rule for the whole runbook: the VPS's other services (Traefik and the rest)
are only read, never changed.

Commands marked "on the VPS" run after you log in with
`ssh <VPS_USER>@<VPS_ADDRESS>`. Commands marked "on your computer" run in
your own terminal.

## One-time setup (steps 1 to 9)

### Step 1. Point the web address at the VPS

At your domain provider, add an A record: name `<APP_HOST>`, value
`<VPS_ADDRESS>`. Wait a few minutes.

Check, on your computer:

```
nslookup <APP_HOST>
```

It should show `<VPS_ADDRESS>`.

### Step 2. Read Traefik's names (read only)

You need four values: the entrypoint, the certificate resolver, the Docker
network and its address range. They go into `.env` in step 3.

2a. On the VPS, find where Traefik's Compose file is:

```
docker inspect <TRAEFIK_CONTAINER> --format '{{ index .Config.Labels "com.docker.compose.project.config_files" }}'
```

2b. On the VPS, print the lines that hold the names:

```
grep -nE 'entrypoint|certresolver|network' <PATH_FROM_2a>
```

Write down:

- the entrypoint (often `websecure`) is `TRAEFIK_ENTRYPOINT`
- the certificate resolver is `TRAEFIK_CERTRESOLVER`
- the Docker network is `TRAEFIK_NETWORK`

Do not edit that file.

If 2b shows `network_mode: host`, Traefik has no Docker network. Then do 2d and
2e now, use `pubmedgemini-edge` as `TRAEFIK_NETWORK` and the range 2e prints as
`TRAEFIK_SUBNET`, and skip 2c. Otherwise skip 2d and 2e.

2c. On the VPS, print the address range of that network (replace
`<TRAEFIK_NETWORK>` with the name from 2b):

```
docker network inspect <TRAEFIK_NETWORK> --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}'
```

It prints one or more ranges, each written as `<address>/<size>`. Write it down as
`TRAEFIK_SUBNET`; if it prints more than one, join them with a comma and no
spaces. The gate trusts the forwarded headers only from this range.

2d. Only if Traefik runs with `network_mode: host`: on the VPS, make a network
just for the gate:

```
docker network create pubmedgemini-edge
```

2e. Only in that case: on the VPS, print its address range:

```
docker network inspect pubmedgemini-edge --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}'
```

### Step 3. Make the folder and `.env`

On the VPS, one command per line below.

3a. Make the folder:

```
mkdir -p /opt/pubmedgemini/gate
```

3b. (Before F7b only.) There is no approved list any more: since F7b every
Google account Google has verified may sign in. An old `gate/emails.txt` is not
read and can stay.

3c. Make `.env` private from the start:

```
install -m 600 -o root -g root /dev/null /opt/pubmedgemini/.env
```

3d. Make the database password (the value is not shown) and the database
address that uses it:

```
pw=$(openssl rand -hex 24); printf 'POSTGRES_PASSWORD=%s\nDATABASE_URL=postgresql://postgres:%s@db:5432/postgres\n' "$pw" "$pw" >> /opt/pubmedgemini/.env
```

3e. Make the gate's cookie secret (the value is not shown):

```
echo "OAUTH2_PROXY_COOKIE_SECRET=$(openssl rand -base64 32 | tr -- '+/' '-_')" >> /opt/pubmedgemini/.env
```

3f. Open `.env` and add the remaining names, each as `NAME=value`:

```
nano /opt/pubmedgemini/.env
```

Add these lines (the first three need your values):

```
APP_IMAGE=
APP_HOST=
OWNER_EMAIL=
TRAEFIK_NETWORK=
TRAEFIK_SUBNET=
TRAEFIK_ENTRYPOINT=
TRAEFIK_CERTRESOLVER=
OAUTH2_PROXY_CLIENT_ID=
OAUTH2_PROXY_CLIENT_SECRET=
```

`OWNER_EMAIL` is your own Google address. Leave the last two for step 4.
Leave `APP_IMAGE=` empty; each deploy fills it in. The deploy stops with an
error if this line is missing.

3g. Check the file is private (should start with `-rw-------`):

```
ls -l /opt/pubmedgemini/.env
```

### Step 4. Make the Google sign-in client

In the Google Cloud console:

4a. Open APIs and Services, then OAuth consent screen. Set it up as
"External" and add your allowed addresses as test users.

4b. Open Credentials, then Create credentials, then OAuth client ID.
Type: "Web application".

4c. Under "Authorised redirect URIs" add
`https://<APP_HOST>/oauth2/callback`.

4d. Copy the client ID and secret. On the VPS, open `.env` again and type them
after `OAUTH2_PROXY_CLIENT_ID=` and `OAUTH2_PROXY_CLIENT_SECRET=`:

```
nano /opt/pubmedgemini/.env
```

### Step 5. Make the deploy key

GitHub will log in to the VPS with this key to deploy. It is used for nothing
else. You only need the VPS's web console and GitHub's website. Run the
commands on the VPS as root.

5a. On the VPS, remove any older deploy key line from the allowed keys (if it
says "No such file or directory", go on):

```
sed -i '/pubmedgemini-deploy$/d' /root/.ssh/authorized_keys
```

5b. On the VPS, make the key pair (no passphrase, so GitHub can use it; if it
asks to overwrite, answer `y`):

```
ssh-keygen -t ed25519 -N "" -C pubmedgemini-deploy -f /root/pubmedgemini_deploy
```

5c. On the VPS, allow the public half to log in:

```
cat /root/pubmedgemini_deploy.pub >> /root/.ssh/authorized_keys
```

5d. On the VPS, print the private half as ONE line of letters and digits:

```
base64 -w0 /root/pubmedgemini_deploy; echo
```

5e. On the VPS, print the key's fingerprint and write it down:

```
ssh-keygen -lf /root/pubmedgemini_deploy.pub
```

5f. On GitHub's website, open the repository, then Settings, Secrets and
variables, Actions, New repository secret. Name it `VPS_SSH_KEY` and paste the
line from 5d as the value. Line breaks or spaces added by copying do not
matter. Every deploy prints the key's fingerprint in its log, in the step
"Prepare SSH"; it must equal the one from 5e.

5g. On the VPS, delete both key files now that GitHub has the key:

```
rm /root/pubmedgemini_deploy /root/pubmedgemini_deploy.pub
```

5h. On the VPS, print the VPS's own host key line (this is what keeps host key
checking on). Replace `<VPS_ADDRESS>` with the address:

```
printf '%s %s\n' '<VPS_ADDRESS>' "$(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)"
```

5i. On GitHub's website, add a repository secret named `VPS_KNOWN_HOSTS` and
paste that line as the value.

5j. On GitHub's website, add a repository secret named `VPS_HOST` with the
VPS's address (`<VPS_ADDRESS>`) as the value.

5k. On GitHub's website, add a repository secret named `VPS_USER` with
`<VPS_USER>` as the value.

`<VPS_USER>` must be able to write in `/opt/pubmedgemini` and run `docker`.
The plan keeps `.env` owned by root, so this user is root in practice. If you
would rather use a separate user, tell me before you start; it changes step 3.
The key in 5c is added for root; a separate user would need it in that user's
own `authorized_keys` instead.

**Deploy account: awaiting the owner's decision.**

### Step 6. Let the VPS pull the image

6a. In GitHub, make a token that can only read packages: Settings, Developer
settings, Personal access tokens (classic), tick only `read:packages`.

6b. On the VPS, log in. It asks for the token; the typing is hidden:

```
docker login ghcr.io -u <GITHUB_USER>
```

### Step 7. Firewall (optional: your choice, not required)

Nothing in this setup needs this step. Skip it unless you want it. If you are
unsure, skip it and ask me.

7a. On the VPS, list what is listening now and write down every port:

```
ss -tlnp
```

Anything listed there other than SSH, 80 and 443 that is used from outside
would be blocked by the firewall below.

7b. In the VPS provider's control panel, open its own Firewall page and look at what it
already allows or blocks. If it already filters traffic, you may not need this
step at all. Tell me what both 7a and 7b show before you go on.

7c. If you decide to go ahead: check which port SSH really uses (this should
be 22):

```
ss -tlnp | grep sshd
```

If it shows a different port, stop here and tell me. Use that port in 7d.

7d. Allow SSH first, so you cannot lock yourself out:

```
ufw allow 22/tcp
```

7e. Allow web traffic:

```
ufw allow 80/tcp
```

7f. Allow secure web traffic:

```
ufw allow 443/tcp
```

7g. Read the list before you turn it on. It must show 22, 80 and 443:

```
ufw show added
```

7h. Turn it on (only now):

```
ufw enable
```

7i. Open a second terminal and log in to the VPS again. If that works, you are
safe. If it does not, in the first terminal run `ufw disable`.

```
ssh <VPS_USER>@<VPS_ADDRESS>
```

Note: Docker's own published ports can bypass this firewall.

### Step 8. Nightly backup

The backup should run at 02:30 IST. Cron uses the VPS clock's time zone, so
check that first.

8a. On the VPS, look at the `Time zone:` line:

```
timedatectl
```

8b. Run only the one line below that matches what 8a showed.

If it shows `Etc/UTC` or `UTC` (02:30 IST is 21:00 UTC the evening before):

```
echo '0 21 * * * root /opt/pubmedgemini/backup.sh >> /var/log/pubmedgemini-backup.log 2>&1' > /etc/cron.d/pubmedgemini
```

If it shows `Asia/Kolkata`:

```
echo '30 2 * * * root /opt/pubmedgemini/backup.sh >> /var/log/pubmedgemini-backup.log 2>&1' > /etc/cron.d/pubmedgemini
```

If it shows anything else, stop and tell me what it shows.

8c. Check the line is in place:

```
cat /etc/cron.d/pubmedgemini
```

`backup.sh` arrives on the VPS with the first deploy. The first backup runs the
night after that. It keeps the last 7 daily dumps in `/var/backups/pubmedgemini/`.

### Step 9. Check it works

This comes after the first deploy. A deploy only happens when you tell me
"merge it" and the pull request is merged into `main`.

9a. Open `https://<APP_HOST>` in your browser and sign in with an allowed
address. You should see "Signed in as ...".

9b. Open the same address in a private window and sign in with an address that
is not on the list. Google's sign-in should refuse it.

9c. On the VPS, run the backup once by hand:

```
/opt/pubmedgemini/backup.sh
```

It should print `backup ok:` and a file name.

## Optional: the NCBI key

Nothing is needed on the VPS for this. The app searches PubMed without a key, at
up to 3 requests a second. A free NCBI key (from your NCBI account settings)
raises that to 10. The key and the email are never shown in the logs; the start-up
log line only says `literature ncbi_api_key=true` or `false`.

To add them later:

1. On the VPS, go to the folder:

```
cd /opt/pubmedgemini
```

2. Check for `.env.previous` exactly as in step 2 of "Rollback" below, and remove
it if it is there:

```
ls -l .env.previous
```

3. Open `.env`:

```
nano .env
```

4. Add these two lines at the end. Replace `<key>` with the key and `<address>`
with the email address NCBI may contact about this tool. Save with Ctrl+O, Enter,
then leave with Ctrl+X:

```
NCBI_API_KEY=<key>
NCBI_EMAIL=<address>
```

5. Restart the app so it reads them:

```
docker compose up -d app
```

6. Check that `app` says `healthy`:

```
docker compose ps
```

To remove the key, delete the two lines (step 2 first) and run step 5 again.

## Each doctor's own Gemini key (F7)

Since F7 there is **no Gemini key on the server**. Each doctor pastes their own
free key on the app's "Your key" page; it is kept only in their browser,
sealed with `KEY_COOKIE_SECRET`, and used only while their question runs. The
server never writes a doctor's key anywhere.

### Before you say "merge it" for F7 (one time)

The deploy stops, before anything changes, if `KEY_COOKIE_SECRET` is missing
from `.env`. So add it first.

1. Open the VPS's web console and go to the folder:

```
cd /opt/pubmedgemini
```

2. Check for `.env.previous` exactly as in step 2 of "Rollback" below, and
remove it if it is there:

```
ls -l .env.previous
```

3. Add a new random secret (it is never shown):

```
echo "KEY_COOKIE_SECRET=$(openssl rand -base64 32)" >> .env
```

4. Counting check. It must print `1`:

```
grep -c '^KEY_COOKIE_SECRET=' .env
```

If it prints `2` or more, open `nano .env`, delete every `KEY_COOKIE_SECRET=`
line but the last, save, and run this step again.

Keep this secret as it is from now on. If it is ever changed or lost, every
doctor's saved key stops working and each one pastes their key again (nothing
else is lost).

### After the F7 deploy

5. Remove your old server key; the app no longer reads it:

```
cd /opt/pubmedgemini && sed -i '/^GEMINI_API_KEY=/d' .env
```

6. Check the app started with doctors' own keys. Each must print `1` or more:

```
docker compose logs app | grep -c 'gemini own_keys=true'
docker compose logs app | grep -c 'gemini key_cookie_secret=set'
```

If the second prints `0`, the secret did not reach the app: check step 4.

7. Open `https://<APP_HOST>`, tap **Your key**, paste your own key from
Google AI Studio (made in a project with **billing turned off**) and tap
**Save key**. The page says "Key saved in this browser." Then ask one
question from the Ask page.

### Opening sign-in to everyone (F7b), one time

8. In Google Cloud Console, open the project whose sign-in client the gate uses
(Incisive), then **Google Auth Platform**, then **Audience**. If **Publishing
status** says **Testing**, press **Publish app** and confirm. In Testing, only
the listed test users can sign in. The app asks Google only for the email
address and basic profile.

9. After the F7b deploy, open the site in a private window and sign in with a
Google account that was never on the old list. It must reach the home page.

### Settings you can change later

Add a line the same way (step 2 first, then `nano .env`; these are not
secrets), then restart the app with `docker compose up -d app` and check
`docker compose ps` says `healthy`:

- `MAX_ACTIVE_RUNS`: questions running at once for the whole app (default 2,
  from 1 to 10). A doctor who asks when it is full sees "PubMed Ai is busy
  with other questions. Try again in a minute."
- `GEMINI_RPM`, `GEMINI_TPM`, `GEMINI_RPD`: each doctor's free limits a
  minute and a day (defaults 10, 250000 and 500).

## Dan's link (optional)

Lets Dan, your assistant on this same VPS (the `jarvis-brain` container), ask PubMed Ai
questions for you and fetch the answers and PDFs. The code is `src/pubmedgemini/danlink.py`.

- Dan reaches a small proxy, `danlink`, on a Docker network called `pubmedgemini-danlink`. The
  proxy passes on `/dan/...` paths only, and blanks the sign-in headers. Dan never joins the
  app's internal network, so it cannot reach the database or any other page. Nothing is
  published to the internet.
- Every request needs the token. Every question Dan asks is yours: it shows in your Library,
  counts toward your daily limit, and goes through the same patient-details check.
- Dan sends your free Gemini key with each question. As with your browser's key, the app holds
  it in memory for that run only and never stores it.

To turn it on, add two lines to `/opt/pubmedgemini/.env` and deploy again:

```
COMPOSE_PROFILES=dan
DAN_LINK_TOKEN=<at least 32 random characters, e.g. from: openssl rand -hex 32>
```

Put the same token in Dan's settings (`JARVIS_EVIDENCE_TOKEN`). Dan's compose makes the
`pubmedgemini-danlink` network, so deploy Dan (with that network) before turning this on. With
the profile off, pubmedgemini does not need the network at all. To turn it off, remove both
lines and deploy again.

## Rollback (go back to the previous version)

Rollback changes the app code only. It does not undo database changes.

1. On the VPS, go to the folder:

```
cd /opt/pubmedgemini
```

2. Check whether a deploy that was cut off left its copy of `.env` behind:

```
ls -l .env.previous
```

If it says "No such file or directory", go on to step 3. If it lists the file,
remove it:

```
rm .env.previous
```

Why: the next deploy first puts `.env` back from `.env.previous`, so it would
silently undo your edit. Do this check before every hand edit of `.env`, here
or when you change a secret.

3. List the image versions the VPS still has (newest first):

```
docker images --format '{{.CreatedAt}}  {{.Repository}}:{{.Tag}}' | grep pubmedgemini | sort -r
```

4. Look at which one `.env` uses now:

```
grep '^APP_IMAGE=' .env
```

5. Put the previous one in. Replace `<PREVIOUS_IMAGE>` with the full name from
step 3 (it ends with a long commit code):

```
sed -i 's|^APP_IMAGE=.*|APP_IMAGE=<PREVIOUS_IMAGE>|' .env
```

6. Start it:

```
docker compose up -d
```

7. Check that `app` says `healthy`:

```
docker compose ps
```

The deploy also does this by itself (with the previous `compose.yaml` too) if
the new version does not become healthy, or the gate is not running steadily
(running, and not restarted between two looks 5 seconds apart), within 24
checks (two to four minutes). The GitHub deploy then shows as failed.

## Restore from a backup

Backups are in `/var/backups/pubmedgemini/`, one file per day. Restoring
replaces the current data with the file's data.

1. On the VPS, go to the folder:

```
cd /opt/pubmedgemini
```

2. List the backups and pick a date:

```
ls -l /var/backups/pubmedgemini/
```

3. Make a fresh backup of the current state first, so you can undo:

```
BACKUP_DIR=/var/backups/pubmedgemini-before-restore ./backup.sh
```

**Stop here unless the previous step printed `backup ok`.** Without that copy
there is no way back. Tell me what it printed instead.

4. Stop the app and the gate (the database keeps running):

```
docker compose stop gate app
```

5. Restore. Replace `<DATE>` with the date of the file you picked. It runs as
one transaction and stops at the first error, so it either applies fully or
changes nothing:

```
docker compose exec -T db pg_restore -U postgres -d postgres --clean --if-exists --single-transaction --exit-on-error < /var/backups/pubmedgemini/<DATE>.dump
```

If it prints any error, the data is as it was before step 5. Go on to step 6
to start the app again, and tell me the error.

6. Start them again:

```
docker compose start app gate
```

7. Check that `app` says `healthy`, then open `https://<APP_HOST>`:

```
docker compose ps
```

Note: step 3 saves the current state in its own folder, so it never overwrites
a nightly backup.
