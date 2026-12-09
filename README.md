# clockoutearly-media

The automatic publishing setup for **[@clockoutearly.ai](https://instagram.com/clockoutearly.ai)**: AI shortcuts for your 9–5.

Every day at 18:07 UTC a GitHub Action:
1. renders each post in `content/posts/` into slides (`render.py`, using headless Chrome)
2. publishes the next unpublished, approved post as an Instagram carousel (`publish.py`, using Instagram's official publishing API)
3. commits the images to `media/` (Instagram downloads them from here) and records the post in `content/published.json`

## One-time setup

### 1. Instagram
Create the account and switch it to **Professional → Creator** (Settings → Account type and tools).

### 2. Instagram API token
1. Go to **developers.facebook.com** → My Apps → **Create app**. Pick the Instagram use case ("Manage messaging & content on Instagram").
2. Open **Instagram → API setup with Instagram login**. Add your Instagram account (and add it as an Instagram tester if asked), then click **Generate token**.
3. Copy the **access token** and the **Instagram user ID** shown there.

The app can stay in development mode, because it only posts to your own account.

### 3. Add them as repo secrets
Run each command and paste the value when asked:
```
gh secret set IG_USER_ID -R MaxWCode/clockoutearly-media
gh secret set IG_ACCESS_TOKEN -R MaxWCode/clockoutearly-media
```

### 4. Let the token renew itself (recommended)
The Instagram token lasts 60 days. Every run renews it, and the Action saves the new token back to the repo's secrets. Saving it needs a small GitHub token:

1. GitHub → Settings → Developer settings → **Fine-grained tokens** → Generate new token.
2. Repository access: **only** `clockoutearly-media`.
3. Permissions: **Secrets → Read and write**. Leave everything else off.
4. Save it as a secret:
   ```
   gh secret set SECRETS_PAT -R MaxWCode/clockoutearly-media
   ```

Without this, generate a new Instagram token about every 60 days (step 2) and set it again (step 3).

### 5. Test, then go live
- **Actions → Daily post → Run workflow** with "Dry run" ticked. This renders the slides and shows what would be posted.
- Run it again with "Dry run" unticked to post for real.
- After that, it runs by itself every day.

## Day to day
- **Queue:** run `python3 publish.py --status` locally, or check which posts are in `content/published.json`.
- **Approval:** a post only goes out if its JSON has `"approved": true`.
- **Pausing:** go to Actions → Daily post → ⋯ → Disable workflow.

Fonts: Inter and JetBrains Mono, both under the SIL Open Font License (see `assets/fonts/`).
