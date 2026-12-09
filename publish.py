#!/usr/bin/env python3
"""Publish rendered carousels to Instagram through the official API.

Usage:
    python3 publish.py --next              # publish the next post in the queue
    python3 publish.py --next --dry-run    # show what would happen, change nothing
    python3 publish.py --post 03-screenshot-to-spreadsheet
    python3 publish.py --status            # show the queue

Queue order is the file order of content/posts/*.json. A post is skipped once it
appears in content/published.json. If REQUIRE_APPROVAL=1 (the default), a post is
only published when its JSON has "approved": true.

Instagram fetches images from a public URL, so before publishing, the JPEGs are
copied into media/<post>/ in this (public) repo and pushed; Instagram then reads
them from raw.githubusercontent.com. The publish record is committed and pushed
too, so the GitHub Actions run and any local run share one queue.

Settings come from environment variables (GitHub Actions secrets) or from .env
when run locally (see .env.example).
"""
import os
import argparse
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
POSTS = ROOT / "content" / "posts"
RENDERS = ROOT / "renders"
STATE = ROOT / "content" / "published.json"
ENV = ROOT / ".env"
MEDIA = ROOT / "media"
DEFAULT_BASE_URL = "https://raw.githubusercontent.com/MaxWCode/clockoutearly-media/main/media"
KEYS = ("IG_USER_ID", "IG_ACCESS_TOKEN", "IG_API_VERSION", "MEDIA_BASE_URL",
        "REQUIRE_APPROVAL", "NEW_TOKEN_FILE")


def load_env():
    env = {}
    if ENV.exists():
        for line in ENV.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    for k in KEYS:  # real environment variables (e.g. GitHub secrets) win
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def git(*args, check=True):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=check)


def commit_and_push(paths, message):
    git("add", *paths)
    if git("diff", "--cached", "--quiet", check=False).returncode != 0:
        git("commit", "-q", "-m", message)
        git("pull", "-q", "--rebase")
        git("push", "-q")


def save_env_value(key, value):
    if not ENV.exists():
        return
    lines = ENV.read_text().splitlines()
    lines = [f"{key}={value}" if l.startswith(f"{key}=") else l for l in lines]
    ENV.write_text("\n".join(lines) + "\n")


def load_state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def queue(env):
    state = load_state()
    need_ok = env.get("REQUIRE_APPROVAL", "1") != "0"
    out = []
    for p in sorted(POSTS.glob("*.json")):
        post = json.loads(p.read_text())
        pid = post["id"]
        if pid in state:
            status = f"published {state[pid]['published_at'][:10]}"
        elif need_ok and not post.get("approved"):
            status = "waiting for approval"
        else:
            status = "ready"
        out.append((pid, status))
    return out


class IG:
    def __init__(self, env):
        self.user = env["IG_USER_ID"]
        self.token = env["IG_ACCESS_TOKEN"]
        self.base = f"https://graph.instagram.com/{env.get('IG_API_VERSION', 'v24.0')}"

    def call(self, method, path, **params):
        params["access_token"] = self.token
        data = urllib.parse.urlencode(params).encode()
        url = f"{self.base}/{path}"
        if method == "GET":
            req = urllib.request.Request(f"{url}?{data.decode()}")
        else:
            req = urllib.request.Request(url, data=data, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            sys.exit(f"Instagram API error on {path}: {e.read().decode()}")

    def wait_ready(self, container_id):
        for _ in range(30):
            status = self.call("GET", container_id, fields="status_code")["status_code"]
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):
                sys.exit(f"Container {container_id} failed with status {status}")
            time.sleep(5)
        sys.exit(f"Container {container_id} was not ready after 150 seconds")

    def publish_carousel(self, image_urls, caption):
        if not 2 <= len(image_urls) <= 10:
            sys.exit(f"Instagram's API takes 2-10 carousel images; this post has {len(image_urls)}.")
        children = []
        for url in image_urls:
            c = self.call("POST", f"{self.user}/media", image_url=url, is_carousel_item="true")["id"]
            children.append(c)
        for c in children:
            self.wait_ready(c)
        parent = self.call("POST", f"{self.user}/media", media_type="CAROUSEL",
                           children=",".join(children), caption=caption)["id"]
        self.wait_ready(parent)
        return self.call("POST", f"{self.user}/media_publish", creation_id=parent)["id"]


def refresh_token(env):
    """Long-lived tokens last 60 days. Refreshing extends them; Instagram only allows it
    once the token is at least 24 hours old, so a failure here is harmless."""
    url = ("https://graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token&access_token="
           + urllib.parse.quote(env["IG_ACCESS_TOKEN"]))
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            new = json.loads(r.read())["access_token"]
        if new != env["IG_ACCESS_TOKEN"]:
            save_env_value("IG_ACCESS_TOKEN", new)
            if env.get("NEW_TOKEN_FILE"):  # GitHub Actions stores it back as a secret
                Path(env["NEW_TOKEN_FILE"]).write_text(new)
            env["IG_ACCESS_TOKEN"] = new
            print("Access token refreshed (new token).")
        else:
            print("Access token refreshed.")
    except Exception as e:  # noqa: BLE001 - refresh is best-effort
        print(f"Token refresh skipped ({e}).")


def upload_images(env, pid, dry_run):
    base = env.get("MEDIA_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    jpgs = sorted((RENDERS / pid).glob("*.jpg"))
    if not jpgs:
        sys.exit(f"No rendered images for {pid}. Run: python3 render.py {pid}")
    urls = [f"{base}/{pid}/{j.name}" for j in jpgs]
    if dry_run:
        return urls
    (MEDIA / pid).mkdir(parents=True, exist_ok=True)
    for j in jpgs:
        shutil.copy2(j, MEDIA / pid / j.name)
    commit_and_push([str(MEDIA / pid)], f"Add images for {pid}")
    for url in urls:  # wait until the public URLs actually serve the images
        for _ in range(24):
            try:
                with urllib.request.urlopen(url, timeout=20) as r:
                    if r.status == 200:
                        break
            except urllib.error.URLError:
                pass
            time.sleep(5)
        else:
            sys.exit(f"Image never became public: {url}")
    return urls


def publish(env, pid, dry_run):
    post = json.loads((POSTS / f"{pid}.json").read_text())
    urls = upload_images(env, pid, dry_run)
    if dry_run:
        print(f"[dry run] would publish {pid} with {len(urls)} slides:")
        for u in urls:
            print("   ", u)
        print("[dry run] caption:\n" + post["caption"])
        return
    refresh_token(env)
    media_id = IG(env).publish_carousel(urls, post["caption"])
    state = load_state()
    state[pid] = {"media_id": media_id, "published_at": datetime.now(timezone.utc).isoformat()}
    STATE.write_text(json.dumps(state, indent=2) + "\n")
    commit_and_push([str(STATE)], f"Published {pid}")
    print(f"Published {pid} (media id {media_id}).")


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--next", action="store_true")
    g.add_argument("--post")
    g.add_argument("--status", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    env = load_env()

    if args.status:
        for pid, status in queue(env):
            print(f"{status:24} {pid}")
        return

    if not args.dry_run:
        missing = [k for k in ("IG_USER_ID", "IG_ACCESS_TOKEN") if not env.get(k)]
        if missing:
            sys.exit(f"Missing: {', '.join(missing)}. Set them as GitHub secrets, or in .env locally. "
                     "See README.md.")

    if args.post:
        publish(env, args.post, args.dry_run)
        return
    ready = [pid for pid, s in queue(env) if s == "ready"]
    if not ready:
        print("Nothing ready to publish. Add or approve posts in content/posts/.")
        return
    publish(env, ready[0], args.dry_run)


if __name__ == "__main__":
    main()
