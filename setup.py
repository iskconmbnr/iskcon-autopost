"""Connects Telegram, Instagram, Facebook, Cloudflare and GitHub. Keys are typed hidden and go only to GitHub's secret store."""
import base64, getpass, hashlib, hmac, io, json, os, platform, re, secrets as rnd, shutil, subprocess, sys, tarfile, tempfile, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

import rules

HERE = Path(__file__).resolve().parent
REPO = "iskcon-autopost"
BASE = Path.home() / ".config/iskcon-autopost"
PAGE = "Iskcon Mahabubnagar IBVC"
APP = "30121404684151121"  # the Meta app "ISKCON Autopost"; this number is not secret
NEED = ("pages_show_list", "pages_read_engagement", "pages_manage_posts", "pages_manage_metadata",
        "instagram_basic", "instagram_content_publish", "instagram_manage_comments")
TG = os.environ.get("TG_BASE", "https://api.telegram.org")
NODE = os.environ.get("NODE_BASE", "https://nodejs.org/dist")
GH = os.environ.get("GH_API", "https://api.github.com")
WRANGLER = "wrangler@4.177.0"
FB = os.environ.get("FB_BASE", "https://graph.facebook.com")
V = json.loads((HERE / "config.json").read_text("utf-8"))["graph_version"]
VERIFY = "iskcon108"


def get(url, headers=None, data=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}, data=urllib.parse.urlencode(data).encode() if data else None), timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except ValueError:
            return {}
    except (urllib.error.URLError, TimeoutError):
        sys.exit("\nNo internet connection. Please check it and run the same command again.")


def quiet_stop(kind, err, tb):
    """Error details can contain a key, so they are never printed."""
    if kind is KeyboardInterrupt:
        print("\nStopped. Run the same command again any time.")
    else:
        line = tb
        while line.tb_next:
            line = line.tb_next
        print(f"\nSetup stopped because of an unexpected problem ({kind.__name__}, line {line.tb_lineno}).\nYour keys were not shown. Run the same command again.")


sys.excepthook = quiet_stop


def ask_key(prompt):
    raw = getpass.getpass(prompt)
    print("Received, checking..." if raw.strip() else "Nothing was pasted.")
    return raw


def telegram_key(raw):
    """Finds the key even if it was pasted several times or with other text."""
    found = set(re.findall(r"\d{6,12}:[A-Za-z0-9_-]{35}", raw))
    return found.pop() if len(found) == 1 else ""


def long_key(raw):
    s = re.sub(r"\x1b\[[0-9;]*[A-Za-z~]|\s", "", raw)
    whole = re.fullmatch(r"(.{40,}?)\1*", s)
    s = whole.group(1) if whole else s
    return s if re.fullmatch(r"[A-Za-z0-9_-]{40,}", s) else ""


def run(*a, cwd=HERE, text=None, ok=False):
    r = subprocess.run(a, cwd=cwd, input=text, capture_output=True, text=True)
    if r.returncode and not ok:
        sys.exit(f"\nThis step failed: {' '.join(a[:4])}\n{r.stderr.strip()}\nRun the same command again after fixing it.")
    return r


def telegram():
    print("\n--- 2 of 4: Telegram ---")
    print("In Telegram, open the BotFather chat and copy the key (token) of your ISKCON bot.")
    while True:
        t = telegram_key(ask_key("Paste the Telegram key ONE time (you will see nothing), then press Enter: "))
        me = get(f"{TG}/bot{t}/getMe") if t else {}
        if me.get("ok"):
            break
        print("That key did not work. Please copy it again.")
    bot = me["result"]["username"]
    if input(f"Is @{bot} the ISKCON bot? y/n: ").strip().lower() != "y":
        return telegram()
    get(f"{TG}/bot{t}/deleteWebhook")  # only while setting up; the robot turns it on again
    while True:
        ups = get(f"{TG}/bot{t}/getUpdates?timeout=0").get("result", [])
        people = {}
        for u in ups:
            m = u.get("message", {})
            if m.get("chat", {}).get("type") == "private":
                people[m["from"]["id"]] = m["from"]
        for i, p in people.items():
            name = " ".join(filter(None, [p.get("first_name"), p.get("last_name")]))
            user = f" (@{p['username']})" if p.get("username") else ""
            if input(f"Is this your Telegram account: {name}{user}? y/n: ").strip().lower() == "y":
                return t, str(i)
        input(f"Send the word hi to @{bot} in Telegram, then press Enter here: ")


def facebook(hook):
    print("\n--- 3 of 4: Facebook and Instagram, one key for both ---")
    print(f"Open https://developers.facebook.com/apps/{APP}/settings/basic/ and press Show next to App secret.")
    while True:
        secret = "".join(ask_key("Paste the App secret ONE time (you will see nothing), then press Enter: ").split())
        print("""
Now open https://developers.facebook.com/tools/explorer
1. At "Meta App" choose ISKCON Autopost. At "User or Page" choose "Get User Access Token".
2. At "Add a permission" add these seven:""")
        print("     " + "\n     ".join(NEED))
        print(f"""3. Press "Generate Access Token". In the window, choose the Page {PAGE}
   and the Instagram account iskconmahabhubnagar, and allow everything asked.
4. Copy the token at the top.
""")
        user = long_key(ask_key("Paste that token ONE time (you will see nothing), then press Enter: "))
        if not (secret and user):
            print("Something was missing. Please try again.\n")
            continue
        long = get(f"{FB}/{V}/oauth/access_token", data={"grant_type": "fb_exchange_token", "client_id": APP, "client_secret": secret, "fb_exchange_token": user}).get("access_token")
        if not long:
            print("Facebook did not accept these. Check that the secret and the token are both from the app ISKCON Autopost.\n")
            continue
        app = {"Authorization": f"Bearer {APP}|{secret}"}
        info = get(f"{FB}/{V}/debug_token", app, {"input_token": long, "method": "get"}).get("data", {})
        missing = [x for x in NEED if x not in info.get("scopes", [])]
        if missing:
            print("These permissions are missing: " + ", ".join(missing) + "\nPlease make the token again with all seven.\n")
            continue
        pages = get(f"{FB}/{V}/me/accounts?fields=id,name,access_token&limit=100", {"Authorization": "Bearer " + long}).get("data", [])
        page = next((p for p in pages if input(f"Post to the Facebook Page \"{p['name']}\"? y/n: ").strip().lower() == "y"), None)
        if not page:
            print(f"No Page was chosen. Make the token again and tick the Page {PAGE}. If it is not offered, also add the permission business_management.\n")
            continue
        key = {"Authorization": "Bearer " + page["access_token"]}
        insta = get(f"{FB}/{V}/{page['id']}?fields=instagram_business_account%7Bid,username%7D", key).get("instagram_business_account")
        if not insta:
            print("Facebook does not show an Instagram account for this Page. Make the token again and tick the Instagram account too.\n")
            continue
        if input(f"Post to Instagram @{insta.get('username', insta['id'])}? y/n: ").strip().lower() != "y":
            continue
        ends = get(f"{FB}/{V}/debug_token", app, {"input_token": page["access_token"], "method": "get"}).get("data", {}).get("expires_at")
        if ends:
            print("Note: this key stops on " + datetime.fromtimestamp(ends).strftime("%d %b %Y") + ". Run this setup again before then.")
        a = get(f"{FB}/{V}/{APP}/subscriptions", app, {"object": "instagram", "callback_url": hook, "verify_token": VERIFY, "fields": "comments"}).get("success")
        b = get(f"{FB}/{V}/{page['id']}/subscribed_apps", key, {"subscribed_fields": "feed"}).get("success")
        print("Meta was asked to send new comments to your robot at once. ✅" if a and b else "Instant comments could not be switched on. The hourly check will still answer them.")
        return page["access_token"], str(page["id"]), str(insta["id"])


def node_path():
    """Cloudflare's tool needs a new Node. If the laptop has an older one, a private copy is used and nothing else changes."""
    def good(exe):
        try:
            v = subprocess.run([exe, "-v"], capture_output=True, text=True).stdout.strip().lstrip("v").split(".")
            return tuple(map(int, v[:2])) >= (22, 19)
        except (OSError, ValueError):
            return False
    have = shutil.which("node")
    if have and shutil.which("npx") and good(have):
        return os.environ["PATH"]
    home = Path.home() / ".local/share/iskcon-node"
    if not good(str(home / "bin/node")):
        cpu = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine())
        if not cpu:
            sys.exit("This laptop's processor is not supported by the Cloudflare tool.")
        print("Downloading a helper program (Node, about 55 MB)...")
        with urllib.request.urlopen(f"{NODE}/latest-v22.x/SHASUMS256.txt", timeout=60) as r:
            want, name = next(x.split() for x in r.read().decode().splitlines() if x.endswith(f"-linux-{cpu}.tar.gz"))
        with urllib.request.urlopen(f"{NODE}/latest-v22.x/{name}", timeout=600) as r:
            raw = r.read()
        if hashlib.sha256(raw).hexdigest() != want:
            sys.exit("The download was damaged. Run the same command again.")
        shutil.rmtree(home, ignore_errors=True)
        home.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=home.parent) as d:
            with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                t.extractall(d, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
            (Path(d) / name.removesuffix(".tar.gz")).rename(home)
    return f"{home / 'bin'}:{os.environ['PATH']}"


def private():
    """Kept only on this laptop, so the Cloudflare address stays the same after every update."""
    f = BASE / "private.json"
    p = json.loads(f.read_text()) if f.exists() else {}
    if "robot_key" not in p:
        p["robot_key"] = rnd.token_urlsafe(32)
        remember(p)
    return p


def remember(p):
    f = BASE / "private.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.touch(mode=0o600)
    f.write_text(json.dumps(p))


def wrangler():
    home = BASE / "cloudflare"   # its own home, so another Cloudflare login on this laptop is not touched
    home.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PATH=node_path(), HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), npm_config_ignore_scripts="true", npm_config_update_notifier="false",
               WRANGLER_SEND_METRICS="false", WRANGLER_HIDE_BANNER="true")
    return ["npx", "--yes", WRANGLER], dict(cwd=HERE / "worker", env=env)


def start_robot(full, key):
    """Starts one run with this key. This is also the test that the key is right."""
    req = urllib.request.Request(f"{GH}/repos/{full}/actions/workflows/autopost.yml/dispatches", data=b'{"ref":"main"}', method="POST",
                                 headers={"Authorization": "Bearer " + key, "Accept": "application/vnd.github+json", "User-Agent": "iskcon-setup"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status < 300
    except (urllib.error.URLError, TimeoutError):
        return False


def timer(full):
    """Lets Cloudflare start the GitHub robot when you send a post."""
    print("\n--- Last step: let Cloudflare start the robot ---")
    p = private()
    if p.get("timer") == full and input("Your start key is already saved. Keep it? y/n: ").strip().lower() == "y":
        return
    q = urllib.parse.urlencode({"name": "ISKCON autopost start", "description": "Lets Cloudflare start the autopost robot",
                                "target_name": full.split("/")[0], "expires_in": "none", "actions": "write"})
    print(f"""Make one small GitHub key. It can only start this one project.

1. Open this page in the Chrome window where GitHub shows {full.split("/")[0]}:
   https://github.com/settings/personal-access-tokens/new?{q}
2. At "Repository access" choose "Only select repositories", then pick: {full.split("/")[1]}
3. Change nothing else. Press "Generate token" and copy the key.
""")
    while True:
        key = long_key(ask_key("Paste the GitHub key ONE time (you will see nothing), then press Enter: "))
        if key.startswith("github_pat_") and start_robot(full, key):
            break
        print("That key could not start the robot. Check step 2 (the right project) and that Actions says \"Read and write\", then copy it again.")
    tool, where = wrangler()
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "key.json"
        f.touch(mode=0o600)
        f.write_text(json.dumps({"GH_KEY": key, "REPO": full}))
        if subprocess.run([*tool, "secret", "bulk", str(f)], capture_output=True, **where).returncode:
            sys.exit("The key works, but Cloudflare did not save it. Run the same command again.")
    p["timer"] = full
    remember(p)
    print("Done. ✅ Cloudflare can now start your robot at once.")


def cloudflare():
    print("\n--- 1 of 4: Cloudflare ---")
    p = private()
    rules.write()
    tool, where = wrangler()
    env = where["env"]
    print("Getting the Cloudflare tool ready (first time takes a minute)...")
    if subprocess.run([*tool, "--version"], cwd=HERE / "worker", env=env, capture_output=True).returncode:
        sys.exit("The Cloudflare tool could not be downloaded. Check the internet and run the same command again.")
    while True:
        r = subprocess.run([*tool, "whoami", "--json"], cwd=HERE / "worker", env=env, capture_output=True, text=True)
        if r.returncode == 0:
            try:
                email = json.loads(r.stdout[r.stdout.index("{"):]).get("email") or "unknown"
            except ValueError:
                email = "unknown"
            if private().get("cloudflare") == email or input(f"Cloudflare account: {email}. Is this the ISKCON account? y/n: ").strip().lower() == "y":
                remember(dict(private(), cloudflare=email))
                break
            subprocess.run([*tool, "logout"], cwd=HERE / "worker", env=env, capture_output=True)
        print("\nA long link will appear below. Open it in the Chrome window where ISKCON's Cloudflare is logged in, then press Allow.")
        input("Press Enter to show the link: ")
        subprocess.run([*tool, "login", "--browser=false"], cwd=HERE / "worker", env=env)
    p = private()
    with tempfile.TemporaryDirectory() as d:
        out, sec = Path(d) / "out", Path(d) / "secrets.json"
        sec.touch(mode=0o600)
        sec.write_text(json.dumps({"ROBOT_KEY": p["robot_key"]}))
        print("If it asks to register a workers.dev subdomain, answer y and type any free name, for example: iskconmbnr108\n")
        r = subprocess.run([*tool, "deploy", "--secrets-file", str(sec)], cwd=HERE / "worker", env=dict(env, WRANGLER_OUTPUT_FILE_PATH=str(out)))
        rows = [json.loads(x) for x in out.read_text().splitlines()] if out.exists() else []
    url = next((t for x in rows if x.get("type") == "deploy" for t in x.get("targets") or [] if ".workers.dev" in t), None)
    if r.returncode or not url:
        sys.exit("\nCloudflare did not finish. If it asked you to confirm your email, open that email first. Then run the same command again.")
    url = url if url.startswith("http") else "https://" + url
    hook = f"{url}/hook/" + hmac.new(p["robot_key"].encode(), b"hook", hashlib.sha256).hexdigest()[:32]
    print("Checking that it answers (a new address can take a few minutes)...")
    for _ in range(40):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{hook}?hub.mode=subscribe&hub.verify_token={VERIFY}&hub.challenge=ok108", headers={"User-Agent": "iskcon-setup"}), timeout=20) as r:
                if r.read() == b"ok108":
                    print("It answers. ✅")
                    return url, p["robot_key"], hook
        except (OSError, ValueError):
            pass
        time.sleep(float(os.environ.get("WAIT", "8")))
    sys.exit("The new address does not answer yet. Wait 10 minutes and run the same command again.")


def saved_setup():
    """The project page from an earlier setup, if all its keys are still stored there."""
    user = run("gh", "api", "user", "--jq", ".login").stdout.strip()
    r = run("gh", "secret", "list", "-R", f"{user}/{REPO}", ok=True)
    have = {x.split("\t")[0] for x in r.stdout.splitlines()}
    return r.returncode == 0 and {"TG_TOKEN", "TG_OWNER", "IG_USER_ID", "FB_TOKEN", "FB_PAGE_ID", "TOKEN_KEY"} <= have


def github(secrets):
    print("\n--- 4 of 4: GitHub ---")
    user = run("gh", "api", "user", "--jq", ".login").stdout.strip()
    full = f"{user}/{REPO}"
    exists = run("gh", "repo", "view", full, ok=True).returncode == 0
    if not exists:
        print(f"This makes a PUBLIC page: github.com/{full}\nAnyone can see the images waiting there. Your keys stay secret.")
        if input("Create it? y/n: ").strip().lower() != "y":
            sys.exit("Stopped. Nothing was created.")
        run("gh", "repo", "create", full, "--public")
    old = [x.split("\t")[0] for x in run("gh", "secret", "list", "-R", full).stdout.splitlines()]
    if "TOKEN_KEY" not in old:
        secrets["TOKEN_KEY"] = base64.urlsafe_b64encode(os.urandom(32)).decode()
    for k, v in secrets.items():
        run("gh", "secret", "set", k, "-R", full, text=v)
    url = f"https://github.com/{full}.git"
    who = ("-c", f"user.name={user}", "-c", f"user.email={user}@users.noreply.github.com")
    with tempfile.TemporaryDirectory() as d:
        if not run("git", "ls-remote", "--heads", url, "data").stdout.strip():
            (Path(d) / "state.json").write_text(json.dumps({"refreshed": datetime.now(timezone.utc).isoformat()}))
            run("git", "init", "-q", "-b", "data", cwd=d)
            run("git", "add", "-A", cwd=d)
            run("git", *who, "commit", "-q", "-m", "data", cwd=d)
            run("git", "push", "-q", url, "data", cwd=d)
    if not (HERE / ".git").exists():
        run("git", "init", "-q", "-b", "main")
    run("git", "add", "-A")
    run("git", *who, "commit", "-q", "--allow-empty", "-m", "Autopost code")
    run("git", "push", "-q", "--force", url, "HEAD:main")
    run("gh", "repo", "edit", full, "--default-branch", "main")
    for _ in range(12):
        if run("gh", "workflow", "run", "autopost.yml", "-R", full, "--ref", "main", ok=True).returncode == 0:
            break
        time.sleep(5)
    else:
        print(f"Open github.com/{full}/actions and press Run workflow once.")
    return full


def restore():
    """Some apps drop files whose names start with a dot, so copies are kept under plain names."""
    for a, b in (("workflow.yml", ".github/workflows/autopost.yml"), ("gitignore.txt", ".gitignore")):
        if (HERE / a).exists():
            (HERE / b).parent.mkdir(parents=True, exist_ok=True)
            (HERE / b).write_text((HERE / a).read_text("utf-8"), "utf-8")


if __name__ == "__main__":
    restore()
    print("ISKCON autopost setup. Nothing is posted or answered until you turn it on in your bot.")
    keep = saved_setup() and input("\nYour keys are already saved. Keep them and only update the code? y/n: ").strip().lower() == "y"
    url, key, hook = cloudflare()
    if keep:
        full = github({"WORKER_URL": url, "ROBOT_KEY": key})
        timer(full)
        print(f"\n✅ Update finished: github.com/{full}\nYour keys, waiting posts and on/off choices are unchanged.")
        sys.exit()
    tt, owner = telegram()
    ft, fbid, igid = facebook(hook)
    full = github({"TG_TOKEN": tt, "TG_OWNER": owner, "IG_USER_ID": igid, "FB_TOKEN": ft, "FB_PAGE_ID": fbid, "WORKER_URL": url, "ROBOT_KEY": key})
    timer(full)
    print(f"""\n✅ Setup finished: github.com/{full}
Wait 3 minutes. Then send one image to your ISKCON bot and type: darshan
A preview comes back in Telegram. Posting is OFF until you send: live on
Comment replies are OFF until you send: replies on""")
