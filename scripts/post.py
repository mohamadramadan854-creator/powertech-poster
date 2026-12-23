"""Powertech Instagram poster.

Reads posts/queue.json and publishes every post that is approved, not yet
posted, and due (its Dubai date and time has passed). Uses the official
Instagram API, so no password is ever stored.

Commands:
  python scripts/post.py check   -> confirms the access key works (prints the account name only)
  python scripts/post.py run     -> posts what is due (only when config.json has "live": true)
  python scripts/post.py recent  -> lists the last few posts with likes and comments

The access key comes from the IG_ACCESS_TOKEN environment variable, which
GitHub fills in from the repository's secrets. It is never printed.
"""

import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config.json")
QUEUE_PATH = os.path.join(ROOT, "posts", "queue.json")
IMAGES_DIR = os.path.join(ROOT, "posts", "images")

# Instagram API with Facebook Login uses graph.facebook.com,
# Instagram API with Instagram Login uses graph.instagram.com.
# We try both and keep whichever accepts the key.
HOSTS = ["graph.facebook.com", "graph.instagram.com"]


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def token():
    t = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not t:
        sys.exit("No access key found. Add IG_ACCESS_TOKEN in the repository's secrets.")
    return t


def call(host, version, path, method="GET", params=None):
    params = dict(params or {})
    url = f"https://{host}/{version}/{path}"
    headers = {"Authorization": f"Bearer {token()}"}
    data = None
    if method == "GET":
        if params:
            url += "?" + urllib.parse.urlencode(params)
    else:
        data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            msg = json.loads(body).get("error", {}).get("message", body)
        except ValueError:
            msg = body
        raise RuntimeError(f"{host} answered {e.code}: {msg}") from None


def find_host(cfg):
    errors = []
    for host in HOSTS:
        try:
            info = call(host, cfg["api_version"], cfg["ig_user_id"], params={"fields": "username"})
            return host, info.get("username", "?")
        except RuntimeError as e:
            errors.append(str(e))
    sys.exit("The access key didn't work on either Instagram host:\n" + "\n".join(errors))


def repo_raw_base():
    repo = os.environ.get("GITHUB_REPOSITORY", "mohamadramadan854-creator/powertech-poster")
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    return f"https://raw.githubusercontent.com/{repo}/{branch}/posts/images/"


def due(post, now_local):
    when = dt.datetime.strptime(f"{post['date']} {post['time']}", "%Y-%m-%d %H:%M")
    return when <= now_local


def image_url_for(image):
    if not image.lower().endswith((".jpg", ".jpeg")):
        raise RuntimeError(f"{image} isn't a JPEG. Instagram only takes JPEG photos.")
    if not os.path.exists(os.path.join(IMAGES_DIR, image)):
        raise RuntimeError(f"{image} isn't in posts/images.")
    return repo_raw_base() + urllib.parse.quote(image)


def wait_ready(host, v, cid, label):
    # Checks once a minute, up to 5 minutes, as Meta's docs suggest.
    for _ in range(6):
        status = call(host, v, cid, params={"fields": "status_code"}).get("status_code")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram couldn't prepare {label} (status {status}).")
        time.sleep(60)
    raise RuntimeError(f"Instagram was still preparing {label} after 5 minutes.")


def recent_media(host, cfg, limit=25):
    data = call(host, cfg["api_version"], f"{cfg['ig_user_id']}/media",
                params={"fields": "id,caption,timestamp,like_count,comments_count,permalink", "limit": limit})
    return data.get("data", [])


def already_posted(host, cfg, post):
    """Safety net: if a post with the same caption is already on the account, don't post it again."""
    want = (post.get("caption") or "").strip()
    if not want:
        return None
    for m in recent_media(host, cfg):
        if (m.get("caption") or "").strip() == want:
            return m["id"]
    return None


def publish(host, cfg, post):
    v, ig = cfg["api_version"], cfg["ig_user_id"]
    images = post.get("images") or [post["image"]]
    caption = post.get("caption", "")

    if len(images) == 1:
        container = call(host, v, f"{ig}/media", "POST",
                         {"image_url": image_url_for(images[0]), "caption": caption})
        cid = container["id"]
        wait_ready(host, v, cid, images[0])
    else:
        if len(images) > 10:
            raise RuntimeError("A carousel can have at most 10 photos.")
        children = []
        for img in images:
            child = call(host, v, f"{ig}/media", "POST",
                         {"image_url": image_url_for(img), "is_carousel_item": "true"})
            wait_ready(host, v, child["id"], img)
            children.append(child["id"])
        container = call(host, v, f"{ig}/media", "POST",
                         {"media_type": "CAROUSEL", "children": ",".join(children), "caption": caption})
        cid = container["id"]
        wait_ready(host, v, cid, "the carousel")

    result = call(host, v, f"{ig}/media_publish", "POST", {"creation_id": cid})
    return result["id"]


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    cfg = load_json(CONFIG_PATH)
    host, username = find_host(cfg)
    print(f"Access key works for @{username} (via {host}).")
    if cmd == "check":
        return
    if cmd == "delete-duplicate":
        # Deletes one post, and only if another post on the account has the exact same caption.
        target = os.environ.get("MEDIA_ID", "").strip()
        if not target:
            sys.exit("No post id given.")
        media = recent_media(host, cfg, limit=25)
        mine = next((m for m in media if m["id"] == target), None)
        if not mine:
            sys.exit("That post isn't among the account's recent posts. Nothing deleted.")
        twins = [m for m in media if m["id"] != target and (m.get("caption") or "").strip() == (mine.get("caption") or "").strip()]
        if not twins:
            sys.exit("That post has no duplicate, so it was not deleted.")
        result = call(host, cfg["api_version"], target, "DELETE")
        print(f"Deleted duplicate post {target} (likes {mine.get('like_count')}, comments {mine.get('comments_count')}). Kept {twins[0]['id']}. Answer: {result}")
        return
    if cmd == "recent":
        for m in recent_media(host, cfg, limit=6):
            first = (m.get("caption") or "").strip().splitlines()
            print(f"{m.get('timestamp')}  id {m['id']}  likes {m.get('like_count')}  comments {m.get('comments_count')}  "
                  f"{m.get('permalink')}  | {first[2] if len(first) > 2 else (first[0] if first else '')}")
        return

    queue = load_json(QUEUE_PATH)
    now_local = dt.datetime.utcnow() + dt.timedelta(hours=cfg.get("timezone_offset_hours", 4))
    waiting = [p for p in queue if p.get("approved") and not p.get("posted_id") and due(p, now_local)]
    if not waiting:
        print("Nothing due right now.")
        return
    if not cfg.get("live"):
        for p in waiting:
            print(f"Would post {', '.join(p.get('images') or [p.get('image','?')])} (scheduled {p['date']} {p['time']} Dubai). Live mode is off, so nothing was posted.")
        return

    changed = False
    failed = False
    for p in waiting:
        try:
            existing = already_posted(host, cfg, p)
            if existing:
                p["posted_id"] = existing
                p["posted_at"] = now_local.strftime("%Y-%m-%d %H:%M")
                changed = True
                print(f"Already on Instagram, not posting again: {p.get('image') or p['images'][0]}")
                continue
            media_id = publish(host, cfg, p)
            p["posted_id"] = media_id
            p["posted_at"] = now_local.strftime("%Y-%m-%d %H:%M")
            changed = True
            print(f"Posted {p.get('image') or p['images'][0]} post.")
        except RuntimeError as e:
            p["last_error"] = str(e)
            changed = True
            failed = True
            print(f"Couldn't post {p.get('image') or p['images'][0]}: {e}")
    if changed:
        save_json(QUEUE_PATH, queue)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
