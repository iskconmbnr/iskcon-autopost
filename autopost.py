"""ISKCON autopost: Telegram images or video -> Instagram and Facebook Page."""
import hashlib, hmac, io, json, os, re, shutil, subprocess, sys, time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageCms, ImageFilter, ImageOps

import comments
from classify import CFG

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_DIR", ROOT / "data"))
CAPS = json.loads((ROOT / "captions.json").read_text("utf-8"))
ALIAS = {n.lower(): k for k, v in CAPS.items() for n in v["names"]}
TZ = ZoneInfo(CFG["timezone"])
W, H = 1080, 1920
TG = os.environ.get("TG_BASE", "https://api.telegram.org")
FB = os.environ.get("FB_BASE", "https://graph.facebook.com")
FBV = os.environ.get("FBV_BASE", "https://graph-video.facebook.com")
RUP = os.environ.get("RUP_BASE", "https://rupload.facebook.com")
RAW = os.environ.get("RAW_BASE", "https://raw.githubusercontent.com")
POLL = float(os.environ.get("POLL_SECONDS", "10"))
TG_TOKEN, OWNER = os.environ["TG_TOKEN"], int(os.environ["TG_OWNER"])
IG_ID, REPO = os.environ["IG_USER_ID"], os.environ.get("GITHUB_REPOSITORY", "me/repo")
FB_TOKEN, FB_ID = os.environ["FB_TOKEN"], os.environ["FB_PAGE_ID"]
SECRETS = {TG_TOKEN, FB_TOKEN, os.environ["TOKEN_KEY"]} | {os.environ[k] for k in ("ROBOT_KEY", "WORKER_URL") if os.environ.get(k)}
PLACE = {"ig": "Instagram", "fb": "Facebook"}


class IGError(Exception):
    def __init__(self, msg, code=None, sub=None):
        super().__init__(msg)
        self.code, self.sub = code, sub


def clean(x):
    """The run log is public, so no key may ever be printed."""
    s = str(x)
    for k in SECRETS:
        s = s.replace(k, "***")
    return s


def now():
    return datetime.now(TZ)


# ---------- saved data (branch "data", always one commit so it stays small)
def load():
    f = DATA / "state.json"
    s = json.loads(f.read_text("utf-8")) if f.exists() else {}
    for k, v in dict(offset=0, live=False, draft=[], videos=[], queue=[], next_id=1,
                     mode="photo", replies=False, replies_since="",
                     seen=[], people=[], counts={}, posted=[]).items():
        s.setdefault(k, v)
    return s


def git(*a):
    r = subprocess.run(["git", "-C", str(DATA), *a], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(clean(f"git {a[0]} failed: {r.stderr[-300:]}"))
    return r.stdout.strip()


def save(s):
    (DATA / "state.json").write_text(json.dumps(s, ensure_ascii=False, indent=1), "utf-8")
    git("add", "-A")
    if not git("status", "--porcelain"):
        return git("rev-parse", "HEAD")
    git("-c", "user.name=autopost", "-c", "user.email=autopost@users.noreply.github.com",
        "commit", "-q", "--amend", "--reset-author", "-m", "data")
    git("push", "-q", "--force", "origin", "HEAD:data")
    return git("rev-parse", "HEAD")


# ---------- Telegram
def tg(method, files=None, **p):
    r = requests.post(f"{TG}/bot{TG_TOKEN}/{method}", data=p, files=files, timeout=90)
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError(clean(f"Telegram {method}: {j.get('description')}"))
    return j["result"]


def say(text):
    try:
        tg("sendMessage", chat_id=OWNER, text=clean(text)[:4000], disable_web_page_preview="true")
    except Exception as e:
        print("Telegram message not sent:", clean(e))


def tg_download(file_id):
    path = tg("getFile", file_id=file_id)["file_path"]
    r = requests.get(f"{TG}/file/bot{TG_TOKEN}/{path}", timeout=120)
    r.raise_for_status()
    return r.content


HELP = ("🙏 Hare Krishna! How to use\nSend 1 to 10 images, or one video. Then type the topic, for example: ekadashi\n"
        "It posts at once on Instagram and Facebook.\n1 image = post, 2 to 10 images = carousel, video = reel.\n\n"
        "Your own caption: write it after the topic, for example: post Join us this Sunday\n"
        "For a real (not AI) photo or video, type: darshan real\n\nOther words you can send:\n"
        "live on - start real posting\nlive off - stop posting\nreplies on - answer Instagram comments\nreplies off - stop answering\n"
        "status - see what is waiting\nskip - remove the newest waiting post\ncancel - forget images and videos not finished yet\n\nTopics: "
        + ", ".join(CAPS))


# ---------- images
def pad(im, w, h):
    """The whole picture on w x h. Never crops: empty edges get a soft blurred copy."""
    if abs((im.width / im.height) / (w / h) - 1) < 0.01:
        return im.resize((w, h), Image.LANCZOS)
    small = ImageOps.fit(im, (w // 4, h // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(14))
    out = small.resize((w, h), Image.BICUBIC).point(lambda v: int(v * 0.75))
    k = min(w / im.width, h / im.height)
    fg = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    out.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
    return out


def jpg(im):
    b = io.BytesIO()
    im.save(b, "JPEG", quality=92, subsampling=0)
    return b.getvalue()


def open_image(raw):
    im = Image.open(io.BytesIO(raw))
    icc = im.info.get("icc_profile")
    im = ImageOps.exif_transpose(im)
    if icc and im.mode in ("RGB", "RGBA"):
        try:
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                           ImageCms.createProfile("sRGB"), outputMode=im.mode)
        except Exception:
            pass
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        base = Image.new("RGBA", im.size, "white")
        im = Image.alpha_composite(base, im)
    im = im.convert("RGB")
    im.thumbnail((2048, 2048), Image.LANCZOS)
    return im


def feed_image(im):
    """A single Instagram post may be from 4:5 to 1.91:1. Other shapes get soft edges, never a cut."""
    r = im.width / im.height
    if r < 0.8:
        return pad(im, 1080, 1350)
    if r > 1.9:
        return pad(im, 1080, 566)
    return im.resize((1080, round(1080 / r)), Image.LANCZOS)


def probe(path):
    j = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                                  capture_output=True, text=True, check=True).stdout)
    v = next(x for x in j["streams"] if x["codec_type"] == "video" and not x.get("disposition", {}).get("attached_pic"))
    w, h = int(v["width"]), int(v["height"])
    turn = next((abs(int(d["rotation"])) for d in v.get("side_data_list", []) if "rotation" in d), 0)
    if turn % 180 == 90:
        w, h = h, w
    a, _, b = v.get("avg_frame_rate", "30/1").partition("/")
    fps = float(a) / float(b or 1) if float(b or 1) else 30
    return dict(w=w, h=h, sec=float(j["format"].get("duration", 0)), fps=fps,
                sound=any(x["codec_type"] == "audio" for x in j["streams"]))


def video_916(src, dst, i):
    """Whole video on 1080x1920. Never crops: other shapes get soft blurred edges. Sound is kept."""
    fps = 60 if i["fps"] > 45 else 30
    if abs((i["w"] / i["h"]) / (W / H) - 1) < 0.01:
        vf = f"[0:v:0]scale={W}:{H}:flags=lanczos,setsar=1,fps={fps},format=yuv420p[v]"
    else:
        vf = (f"[0:v:0]fps={fps},split[a][b];"
              f"[a]scale={W//4}:{H//4}:force_original_aspect_ratio=increase,crop={W//4}:{H//4},boxblur=12:2,"
              f"scale={W}:{H},eq=brightness=-0.12[bg];"
              f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[v]")
    rate = int(min(8000, 640_000 / max(i["sec"], 1)))  # keeps the file under GitHub's 100 MB limit
    silent = [] if i["sound"] else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), *silent, "-filter_complex", vf, "-map", "[v]",
                    "-map", "0:a:0" if i["sound"] else "1:a:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    "-maxrate", f"{rate}k", "-bufsize", f"{rate * 2}k", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
                    "-shortest", "-movflags", "+faststart", str(dst)], check=True, capture_output=True)


def split(items):
    """Groups of at most 10, and never a last group of 1."""
    out = []
    while len(items) > 10:
        n = 9 if len(items) == 11 else 10
        out.append(items[:n])
        items = items[n:]
    return out + [items]


def make_caption(key, own):
    c = CAPS[key]
    return (f"{own or c['text']}\n\n📍 ISKCON Mahabubnagar (IBVC)\n{CFG['address']}\n\n{c['tags']} #iskcon #iskconmahabubnagar")[:2200]


# ---------- reading the owner's messages
def add_image(s, m):
    if m.get("photo"):
        f = m["photo"][-1]
    else:
        f = m["document"]
        if f.get("file_size", 0) > 20_000_000:
            return say("That file is over 20 MB, so Telegram won't pass it on. Please send a smaller one.")
    if any(d["uid"] == f["file_unique_id"] for d in s["draft"]):
        return
    try:
        im = open_image(tg_download(f["file_id"]))
        tall, single, full = jpg(pad(im, W, H)), jpg(feed_image(im)), jpg(im)
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        print("bad image:", clean(e))
        return say("One image could not be opened. Please send it again.")
    (DATA / "draft").mkdir(exist_ok=True)
    name = f"draft/{m['message_id']}.jpg"
    for kind, data in (("", tall), ("s", single), ("f", full)):
        (DATA / f"draft/{kind}{m['message_id']}.jpg").write_bytes(data)
    s["draft"].append({"uid": f["file_unique_id"], "file": name, "mid": m["message_id"]})


def add_video(s, m):
    f = m.get("video") or m["document"]
    if f.get("file_size", 0) > 20_000_000:
        return say("⚠️ That video is over 20 MB, so Telegram won't pass it on. Send it as a normal video (not as a file), or make it shorter.")
    if any(d["uid"] == f["file_unique_id"] for d in s["videos"]):
        return
    (DATA / "draft").mkdir(exist_ok=True)
    src, name = Path("/tmp") / f"in_{m['message_id']}", f"draft/{m['message_id']}.mp4"
    try:
        src.write_bytes(tg_download(f["file_id"]))
        i = probe(src)
        if not 3 <= i["sec"] <= 900:
            return say("⚠️ A reel must be between 3 seconds and 15 minutes long.")
        video_916(src, DATA / name, i)
    except (subprocess.CalledProcessError, StopIteration, KeyError, ValueError, OSError) as e:
        print("bad video:", type(e).__name__)
        (DATA / name).unlink(missing_ok=True)
        return say("⚠️ That video could not be opened. Please send it again.")
    finally:
        src.unlink(missing_ok=True)
    s["videos"].append({"uid": f["file_unique_id"], "file": name, "mid": m["message_id"]})
    if not i["sound"]:
        say("🔇 This video has no sound. To add a bhajan, type cancel, add the music to the video, and send it again.")


def new_post(s, key, own, kind, ai, sources):
    pid = s["next_id"]
    s["next_id"] += 1
    folder = DATA / "queue" / str(pid)
    folder.mkdir(parents=True, exist_ok=True)
    files, full = [], []
    for i, x in enumerate(sources, 1):
        src = DATA / x["file"]
        name = f"queue/{pid}/{i}{src.suffix}"
        if kind == "reel":
            shutil.move(str(src), str(DATA / name))
            full.append(name)
        else:
            shutil.move(str(src.with_name(("s" if kind == "photo" else "") + src.name)), str(DATA / name))
            full.append(f"queue/{pid}/f{i}.jpg")
            shutil.move(str(src.with_name("f" + src.name)), str(DATA / full[-1]))
            for left in (src, src.with_name("s" + src.name)):
                left.unlink(missing_ok=True)
        files.append(name)
    post = {"id": pid, "kind": kind, "ai": ai, "name": key, "files": files, "full": full, "caption": make_caption(key, own),
            "to": {k: {"status": "waiting", "tries": 0, "link": ""} for k in PLACE}}
    s["queue"].append(post)
    preview(s, post)


def finish(s, key, own):
    first, _, rest = own.partition(" ")
    ai = bool(CFG.get("ai_label"))
    if first.strip(" :,-").lower() == "real":
        ai, own = False, rest.strip(" :,-\n")
    videos = sorted(s["videos"], key=lambda x: x["mid"])
    d = sorted(s["draft"], key=lambda x: x["mid"])
    if not videos and not d:
        return say("I have no image or video yet. Send it first, then type the topic.")
    for v in videos:
        new_post(s, key, own, "reel", ai, [v])
    for group in split(d) if d else []:
        new_post(s, key, own, "carousel" if len(group) > 1 else "photo", ai, group)
    s["videos"], s["draft"] = [], []


def what(post):
    return {"reel": "Reel", "photo": "Post with 1 image"}.get(post["kind"], f"Carousel with {len(post['files'])} images")


def preview(s, post):
    if s["live"]:
        return
    try:
        blobs = [(DATA / f).read_bytes() for f in post["files"]]
        if post["kind"] == "reel":
            if len(blobs[0]) < 49_000_000:
                tg("sendVideo", files={"video": ("reel.mp4", blobs[0], "video/mp4")}, chat_id=OWNER, width=W, height=H, supports_streaming="true")
        elif len(blobs) == 1:
            tg("sendPhoto", files={"photo": ("1.jpg", blobs[0], "image/jpeg")}, chat_id=OWNER)
        else:
            tg("sendMediaGroup", files={f"p{i}": (f"{i}.jpg", b, "image/jpeg") for i, b in enumerate(blobs)}, chat_id=OWNER,
               media=json.dumps([{"type": "photo", "media": f"attach://p{i}"} for i in range(len(blobs))]))
    except Exception as e:
        print("preview not sent:", clean(e))
    say(f"👆 Post {post['id']}: {what(post)}\nAI label on Instagram: {'yes' if post['ai'] else 'no'}\n\nCaption:\n{post['caption']}\n\n"
        "Posting is OFF. If you are happy with this preview, send: live on\nThis post, and all later ones, will then go to Instagram and Facebook at once.\nTo remove it, send: skip")


def waiting(post):
    return all(t["status"] == "waiting" for t in post["to"].values())


def find_topic(t):
    ws = t.replace("\n", " \n ").split(" ")
    ws = [w for w in ws if w]
    for n in (2, 1):
        k = ALIAS.get(" ".join(w.strip(" :,-").lower() for w in ws[:n]))
        if k and len(ws) >= n:
            return k, " ".join(ws[n:]).replace(" \n ", "\n").strip(" :,-\n")
    return None, ""


def text(s, t):
    t = t.strip()
    low = " ".join(t.lower().split())
    stuck = [(p, k) for p in s["queue"] for k, x in p["to"].items() if x["status"] in ("unclear", "problem") or x.get("after") and x["status"] == "waiting"]
    if low in ("/start", "help", "/help", "hi", "hello", "hare krishna"):
        say(HELP)
    elif low == "live on":
        s["live"] = True
        say("✅ Posting is ON. From now on, a post goes out as soon as you type its topic.")
    elif low == "live off":
        s["live"] = False
        say("⏸ Posting is OFF. Nothing will be posted.")
    elif low == "replies on":
        if not s["replies"]:
            s["replies"], s["replies_since"], s["counts"] = True, now().isoformat(), {}
        say("✅ Comment replies are ON for Instagram. I answer only comments made from now on.")
    elif low == "replies off":
        s["replies"] = False
        say("⏸ Comment replies are OFF.")
    elif low == "status":
        lines = [f"Post {p['id']} ({p['name']}): " + ", ".join(f"{PLACE[k]} {x['status']}" for k, x in p["to"].items()) for p in s["queue"]]
        say(f"Posting is {'ON' if s['live'] else 'OFF'}\nComment replies are {'ON' if s['replies'] else 'OFF'}\nInstant replies: {comments.cloud_status(s)}\n"
            f"Hourly check: {comments.timer_status(s)}\nNot finished: {len(s['draft'])} images, {len(s['videos'])} videos\n" + ("\n".join(lines) or "No posts waiting."))
    elif low == "skip":
        w = [p for p in s["queue"] if waiting(p)]
        if w:
            drop(s, w[-1])
            say(f"🗑 Post {w[-1]['id']} removed.")
        else:
            say("There is no waiting post to remove.")
    elif low == "cancel":
        shutil.rmtree(DATA / "draft", ignore_errors=True)
        s["draft"], s["videos"] = [], []
        say("🗑 Unfinished images and videos removed.")
    elif low in ("retry", "done"):
        for p, k in stuck:
            p["to"][k].update(status="waiting" if low == "retry" else "done", tries=0)
            p["to"][k].pop("after", None)
            p["to"][k].pop("told", None)
        tidy_queue(s)
        say("No post needs that." if not stuck else "Okay, trying again now." if low == "retry" else "Okay, marked as finished.")
    elif re.search(r"https?://\S*(chatgpt|openai)\.", low):
        say("⚠️ That is a ChatGPT link, not a picture. Please send the image itself: long-press the image, Copy or Save, then send it here.")
    else:
        key, own = find_topic(t)
        if key:
            finish(s, key, own)
        else:
            say("I don't know that topic, so nothing was posted. Use one of: " + ", ".join(CAPS) + "\nFor your own words, type: post and then your caption.")


def is_video(m):
    return bool(m.get("video")) or str(m.get("document", {}).get("mime_type", "")).startswith("video/")


def is_image(m):
    return bool(m.get("photo")) or str(m.get("document", {}).get("mime_type", "")).startswith("image/")


def collect(s):
    msgs = []
    while True:
        ups = comments.cloud("/inbox", {"after": s["offset"]})
        if ups is None:
            print("no answer from Cloudflare; messages stay there until the next run")
            break
        if not ups:
            break
        s["offset"] = max(u["update_id"] for u in ups)
        msgs += [u["message"] for u in ups if "message" in u]
    before = len(s["draft"]) + len(s["videos"])
    pending = None  # a caption typed on an album counts once the whole album is in
    named = False
    for m in sorted(msgs, key=lambda x: x["message_id"]):
        if m.get("from", {}).get("id") != OWNER or m["chat"].get("type") != "private":
            continue
        if pending and m.get("media_group_id") != pending[0]:
            text(s, pending[1])
            pending = None
        if is_image(m) or is_video(m):
            (add_video if is_video(m) else add_image)(s, m)
            if m.get("caption"):
                pending = (m.get("media_group_id") or m["message_id"], m["caption"])
                named = True
        elif m.get("text"):
            named = True
            text(s, m["text"])
    if pending:
        text(s, pending[1])
    if len(s["draft"]) + len(s["videos"]) > before and not named:
        say(f"📥 I have {len(s['draft'])} image(s) and {len(s['videos'])} video(s). Type the topic to finish, for example: darshan")


def drop(s, post):
    shutil.rmtree(DATA / "queue" / str(post["id"]), ignore_errors=True)
    s["queue"] = [p for p in s["queue"] if p["id"] != post["id"]]


def tidy_queue(s):
    for p in [p for p in s["queue"] if all(t["status"] == "done" for t in p["to"].values())]:
        drop(s, p)


def listen():
    """Telegram hands every message to Cloudflare at once."""
    url = os.environ["WORKER_URL"] + "/telegram"
    if tg("getWebhookInfo").get("url") != url:
        tg("setWebhook", url=url, max_connections=1, allowed_updates='["message"]',
           secret_token=hmac.new(os.environ["ROBOT_KEY"].encode(), b"telegram", hashlib.sha256).hexdigest())
        print("Telegram now talks to Cloudflare")


# ---------- Instagram and Facebook, both with the Page key
def api(method, url, token, files=None, **p):
    kw = {"params": p} if method == "GET" else {"data": p, "files": files}
    try:
        r = requests.request(method, url, timeout=600 if files else 90, headers={"Authorization": "Bearer " + token}, **kw)
    except requests.RequestException as e:
        raise IGError("No clear answer: " + type(e).__name__)
    try:
        j = r.json()
    except ValueError:
        raise IGError(f"No clear answer (HTTP {r.status_code})")
    if isinstance(j, dict) and "error" in j:
        e = j["error"]
        raise IGError(clean(e.get("error_user_msg") or e.get("message")), e.get("code"), e.get("error_subcode"))
    return j


def ig(method, path, **p):
    return api(method, f"{FB}/{CFG['graph_version']}/{path}", FB_TOKEN, **p)


def fb(method, path, files=None, base=FB, **p):
    return api(method, f"{base}/{CFG['graph_version']}/{path}", FB_TOKEN, files, **p)


def wait_ready(cid):
    for _ in range(36):
        j = ig("GET", cid, fields="status_code,status")
        if j.get("status_code") in ("FINISHED", "PUBLISHED"):
            return
        if j.get("status_code") in ("ERROR", "EXPIRED"):
            m = str(j.get("status", "")) or "Instagram could not process the file"
            raise IGError(m, sub=2207009 if "2207009" in m or "aspect" in m.lower() else None)
        time.sleep(POLL)
    raise IGError("Instagram took too long to process the file")


def public_url(f, sha):
    url = f"{RAW}/{REPO}/{sha}/{f}"
    for _ in range(6):
        if requests.head(url, timeout=30, allow_redirects=True).status_code == 200:
            break
        time.sleep(POLL)
    return url


def photo_items(post, sha):
    ids = [ig("POST", f"{IG_ID}/media", image_url=public_url(f, sha), is_carousel_item="true")["id"] for f in post["files"]]
    for c in ids:
        wait_ready(c)
    return ids


def one_photo(post, sha):
    p = dict(image_url=public_url(post["files"][0], sha), caption=post["caption"])
    if post["ai"]:
        p["is_ai_generated"] = "true"
    cid = ig("POST", f"{IG_ID}/media", **p)["id"]
    wait_ready(cid)
    return cid


def upload(c, path):
    uri = c.get("uri") or f"{RUP}/ig-api-upload/{CFG['graph_version']}/{c['id']}"
    if not uri.startswith(RUP + "/"):
        raise IGError("Unexpected upload address")
    body = path.read_bytes()
    r = requests.post(uri, data=body, timeout=600, headers={"Authorization": "OAuth " + FB_TOKEN,
                      "offset": "0", "file_size": str(len(body))})
    if r.status_code >= 300:
        raise IGError(f"Video upload failed (HTTP {r.status_code})")


def reel(post):
    p = dict(media_type="REELS", upload_type="resumable", caption=post["caption"], share_to_feed="true")
    if post["ai"]:
        p["is_ai_generated"] = "true"
    c = ig("POST", f"{IG_ID}/media", **p)
    upload(c, DATA / post["files"][0])
    wait_ready(c["id"])
    return c["id"]


def clip_items(post):
    ids = []
    for f in post["files"]:
        mp4 = Path("/tmp") / f"clip_{post['id']}_{Path(f).stem}.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", "30", "-i", str(DATA / f),
                        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "5", "-c:v", "libx264",
                        "-preset", "veryfast", "-tune", "stillimage", "-crf", "18", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(mp4)], check=True)
        c = ig("POST", f"{IG_ID}/media", media_type="VIDEO", is_carousel_item="true", upload_type="resumable")
        upload(c, mp4)
        ids.append(c["id"])
        mp4.unlink()
    for c in ids:
        wait_ready(c)
    return ids


def carousel(post, ids):
    p = dict(media_type="CAROUSEL", children=",".join(ids), caption=post["caption"])
    if post["ai"]:
        p["is_ai_generated"] = "true"
    cid = ig("POST", f"{IG_ID}/media", **p)["id"]
    wait_ready(cid)
    return cid


def find_live(s, post, since):
    for m in ig("GET", f"{IG_ID}/media", fields="id,caption,timestamp", limit=5).get("data", []):
        t = datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
        if m["id"] not in s["posted"] and t >= since - timedelta(minutes=2) and m.get("caption", "").strip() == post["caption"].strip():
            return m["id"]


def was_cropped(mid):
    try:
        for c in ig("GET", f"{mid}/children", fields="media_type,media_url").get("data", []):
            if c.get("media_type") == "IMAGE" and c.get("media_url"):
                im = Image.open(io.BytesIO(requests.get(c["media_url"], timeout=60).content))
                return im.width / im.height > 0.6
    except Exception as e:
        print("size check skipped:", clean(e))
    return False


def ig_prepare(s, post, sha):
    if post["kind"] == "reel":
        return reel(post)
    if post["kind"] == "photo":
        return one_photo(post, sha)
    if s["mode"] == "photo":
        try:
            return carousel(post, photo_items(post, sha))
        except IGError as e:
            if not (e.code == 36003 or e.sub == 2207009 or "aspect" in str(e).lower()):
                raise
            s["mode"] = "clip"
            say("Instagram refused 9:16 photos, so I am sending them as still 9:16 clips. Nothing is cut.")
    return carousel(post, clip_items(post))


def ig_send(s, post, cid):
    """Returns the link, or None when it is not certain that the post is live."""
    began, mid = now(), None
    try:
        mid = ig("POST", f"{IG_ID}/media_publish", creation_id=cid)["id"]
    except Exception as e:
        print("publish answer:", clean(e))
        for _ in range(3):
            time.sleep(POLL)
            try:
                mid = find_live(s, post, began)
            except Exception:
                pass
            if mid:
                break
    if not mid:
        return None
    s["posted"] = (s["posted"] + [mid])[-30:]
    if post["kind"] == "carousel" and s["mode"] == "photo" and was_cropped(mid):
        s["mode"] = "clip"
        say("⚠️ Instagram cut these photos. From the next carousel I will use still 9:16 clips so nothing is cut.")
    try:
        return ig("GET", mid, fields="permalink").get("permalink") or "posted"
    except Exception:
        return "posted"


# ---------- Facebook Page
def fb_prepare(s, post, sha):
    if post["kind"] != "reel":
        return [fb("POST", f"{FB_ID}/photos", files={"source": (Path(f).name, (DATA / f).read_bytes(), "image/jpeg")}, published="false")["id"] for f in post["full"]]
    path = DATA / post["files"][0]
    if probe(path)["sec"] > 90:  # Facebook takes reels up to 90 seconds; longer ones go as a normal video
        return "video"
    vid = fb("POST", f"{FB_ID}/video_reels", upload_phase="start")["video_id"]
    body = path.read_bytes()
    r = requests.post(f"{RUP}/video-upload/{CFG['graph_version']}/{vid}", data=body, timeout=600,
                      headers={"Authorization": "OAuth " + FB_TOKEN, "offset": "0", "file_size": str(len(body))})
    if r.status_code >= 300:
        raise IGError(f"Video upload failed (HTTP {r.status_code})")
    return vid


def fb_send(s, post, x):
    try:
        if x == "video":
            i = fb("POST", f"{FB_ID}/videos", base=FBV, description=post["caption"],
                   files={"source": ("video.mp4", (DATA / post["files"][0]).read_bytes(), "video/mp4")})["id"]
            return f"https://www.facebook.com/watch/?v={i}"
        if post["kind"] == "reel":
            fb("POST", f"{FB_ID}/video_reels", upload_phase="finish", video_id=x, video_state="PUBLISHED", description=post["caption"])
            return f"https://www.facebook.com/reel/{x}"
        i = fb("POST", f"{FB_ID}/feed", message=post["caption"],
               **{f"attached_media[{n}]": json.dumps({"media_fbid": p}) for n, p in enumerate(x)})["id"]
        return f"https://www.facebook.com/{i}"
    except IGError as e:
        if e.code in (None, 1, 2):  # no clear answer: it may be live
            print("facebook answer:", clean(e))
            return None
        raise


STEPS = {"ig": (ig_prepare, ig_send), "fb": (fb_prepare, fb_send)}


def failed(post, k, e):
    t = post["to"][k]
    t["status"] = "waiting"
    t["tries"] += 1
    t["after"] = (now() + timedelta(minutes=20)).isoformat()
    if t["tries"] >= 3:
        t["status"] = "problem"
    hint = f"\nThe {PLACE[k]} key does not work any more. Please run the setup command again with a new key." if getattr(e, "code", None) == 190 else ""
    say(f"⚠️ Post {post['id']} did not go to {PLACE[k]}: {e}{hint}\n" + ('Send "retry" to try again or "done" to stop trying.'
        if t["status"] == "problem" else 'I will try again within about an hour. To try now, send: retry'))
    print("post failed:", k, clean(e))


def publish(s, post, sha):
    """Each place is separate: a problem on one never repeats the post on the other."""
    links = []
    for k, (prepare, send) in STEPS.items():
        t = post["to"][k]
        if t["status"] != "waiting" or (t.get("after") and now() < datetime.fromisoformat(t["after"])):
            continue
        try:
            ready = prepare(s, post, sha)
        except Exception as e:
            failed(post, k, e)
            save(s)
            continue
        # Saved before publishing: if anything stops now, this post is never sent twice by itself.
        t["status"] = "unclear"
        save(s)
        try:
            link = send(s, post, ready)
        except Exception as e:
            failed(post, k, e)
            save(s)
            continue
        if link:
            t.update(status="done", link=link)
            links.append(f"{PLACE[k]}: {link}")
        else:
            t["told"] = True
            say(f"❓ I am not sure post {post['id']} went live on {PLACE[k]}. Please look there. Send \"done\" if you can see it, or \"retry\" if not.")
        save(s)
    if links:
        say(f"✅ Posted: {post['name']}\n" + "\n".join(links))


def main():
    s = load()
    for p in s["queue"]:
        for k, t in p["to"].items():
            if t["status"] == "unclear" and not t.get("told"):
                t["told"] = True
                say(f"❓ Post {p['id']} stopped halfway on {PLACE[k]}. Please look there, then send \"done\" if you can see it or \"retry\" if not.")
    collect(s)
    comments.sync(s, ig, IG_ID, FB_TOKEN, IGError, say)
    listen()
    sha = save(s)
    for post in list(s["queue"]) if s["live"] else []:
        publish(s, post, sha)
    tidy_queue(s)
    save(s)
    if s["replies"]:
        comments.answer(s, ig, IG_ID, CFG, IGError, save, say)
        save(s)
    print("finished; waiting posts:", len(s["queue"]))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("STOPPED:", type(e).__name__, clean(e))
        say(f"⚠️ The robot stopped: {e}")
        sys.exit(1)
