# One-time setup

You do these steps yourself: they sign in to your accounts and create keys, which nobody else should handle. Every key goes in one place: **GitHub → this repo → Settings → Secrets and variables → Actions → New repository secret**.

You need a computer with Python 3.11 or newer for steps 1 and 2. On it, run once:

```bash
git clone https://github.com/basantmote2080nepal/khulasta-autopost.git
cd khulasta-autopost
pip install -r requirements.txt
```

---

## Step 1 · YouTube (free)

1. Open the Google Cloud console, signed in as **khulastanepal@gmail.com**. Create a project named `khulasta-autopost`.
2. **APIs & Services → Library**: search **YouTube Data API v3** and click **Enable**.
3. **Google Auth Platform** (the OAuth consent screen):
   - Branding: app name `Khulasta Autopost`, support email `khulastanepal@gmail.com`.
   - Audience: **External**. Then click **Publish app** so the status reads **In production**.
     > This matters: while an app is in *Testing*, Google ends its sign-ins after 7 days and posting would stop.
4. **Clients → Create client → Application type: Desktop app**. Copy the **Client ID** and **Client secret**.
5. On your computer, in the repo folder:
   ```bash
   python -m autopost auth youtube --client-id "PASTE_ID" --client-secret "PASTE_SECRET"
   ```
   A browser opens. Sign in as the account that owns the Khulasta channel. If you're asked to pick a channel, pick **खुलस्त**. Google will warn that the app isn't verified; it's your own app, so choose **Advanced → Go to Khulasta Autopost**. The terminal then prints the values to save.
6. Add 3 secrets: `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`.

> Since 2 November 2026, YouTube no longer forces videos uploaded through new, unaudited API projects to private. Uploads go out public.

## Step 2 · Facebook Page (free)

1. Open **developers.facebook.com → My Apps → Create app** and pick the **Business** type. Name it `Khulasta Autopost`. Leave it in development mode; your own Page doesn't need Meta's app review.
2. Add the Pages and Instagram use cases. The permissions you need are:
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`. Add `business_management` too if the Page sits in a Meta business portfolio.
3. **Tools → Graph API Explorer**: choose the app, choose **Get User Access Token**, tick the permissions above, and click **Generate Access Token**. Allow access to the **Khulasta** Page and to the Instagram account. Copy the token.
4. **App settings → Basic**: copy the **App ID** and **App secret**.
5. On your computer:
   ```bash
   python -m autopost auth meta --app-id "APP_ID" --app-secret "APP_SECRET" --user-token "TOKEN_FROM_EXPLORER"
   ```
   It prints `META_PAGE_ID`, `META_PAGE_TOKEN` and, once step 3 is done, `IG_USER_ID`. A Page token made this way doesn't expire unless you change your Facebook password or remove the app.
6. Add the secrets `META_PAGE_ID` and `META_PAGE_TOKEN`.

## Step 3 · Instagram (free)

1. In the Instagram app: **Settings → Account type and tools → Switch to professional account**. Choose **Creator** or **Business**; it's free and you can switch back later.
2. Link Instagram to the Khulasta Facebook Page. One way is Meta Business Suite → Settings → Instagram accounts. Another is the Page's **Linked accounts**.
3. Run the `auth meta` command from step 2 again and add the secret `IG_USER_ID`.

## Step 4 · X (optional, paid)

Since February 2026, X charges for every API post: about **$0.015**, or **$0.20 if the post contains a link**. Skip this step until you want X.

1. Open developer.x.com and create a project and an app.
2. Under **User authentication settings**, choose **Read and write**.
3. Under **Keys and tokens**, generate the **API Key and Secret** and the **Access Token and Secret**. Generate the access token *after* choosing Read and write.
4. Add credits in the developer console.
5. Add the secrets `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN` and `X_ACCESS_SECRET`. Then set `x: enabled: true` in `settings.yaml`.

## Step 5 · TikTok (nothing to set up)

TikTok's rules for its posting API exclude personal tools that post to your own accounts, and apps it hasn't audited can only post privately. So when a TikTok post is due, you get a GitHub issue instead. It contains the video, the cover, the caption and the steps; you post in the app in about a minute.

## Step 6 · Get notifications on your phone

Install the **GitHub** mobile app. Open this repo, tap **Watch → Custom**, tick **Issues**, and allow notifications. TikTok tasks, problems and the **Autopost log** (links after each post) then reach your phone.

## Step 7 · Test it

1. **Actions → autopost → Run workflow → command: check**. The log should list the YouTube channel, the Facebook Page and the Instagram username.
2. Queue a test with `youtube: {privacy: unlisted, …}` and `publish_at: now`, and leave out the other platforms. Push it and watch **Actions**. The unlisted link appears in `status.yaml` and in the Autopost log. Delete the test video afterwards.

## When something stops working

| Message | Fix |
|---|---|
| `invalid_grant` (YouTube) | The sign-in expired or was revoked. Redo step 1.5 and update `YT_REFRESH_TOKEN`. Check that the app is **In production**. |
| `Error validating access token` (Facebook/Instagram) | You changed your password or removed the app. Redo step 2.3–2.5 and update `META_PAGE_TOKEN`. |
| `no linked Instagram professional account` | Do step 3. |
| X `credits are empty` | Add credits, or set `x: enabled: false`. |
