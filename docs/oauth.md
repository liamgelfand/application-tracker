# Signing in to Gmail or Outlook with OAuth

Instead of an app password, an inbox can sign in with OAuth 2.0. AppTracker then
reads mail over IMAP with an access token (SASL `XOAUTH2`) and refreshes the token
by itself.

AppTracker doesn't ship an OAuth client. You register your own (free) and paste its
client ID, plus its secret where there is one, into **Settings → Monitored Inboxes →
Add Inbox**. The secret and all tokens are encrypted in the local database, like
passwords are. The API never returns them.

How sign-in works: when you click **Sign in**, your browser opens the provider's
consent page. After you approve, the provider redirects back to AppTracker at
`http://127.0.0.1:<port>/api/email-accounts/oauth/callback`. The flow uses PKCE and
a single-use `state` value that expires after 10 minutes. AppTracker needs to be
running while you sign in.

## Google (Gmail)

1. Open the [Google Cloud Console](https://console.cloud.google.com/) and create a
   project (or pick an existing one).
2. Under **APIs & Services → Library**, enable the **Gmail API**.
3. Under **APIs & Services → OAuth consent screen**:
   - User type **External**.
   - Add the scope `https://mail.google.com/`. This is the only scope Gmail accepts
     for IMAP. `gmail.readonly` works only with the Gmail REST API, not IMAP.
     AppTracker opens the folder read-only and never changes or deletes mail.
   - Add your Gmail address under **Test users**.
4. Under **APIs & Services → Credentials**, choose **Create credentials → OAuth
   client ID**, application type **Desktop app**. Copy the **Client ID** and
   **Client secret**. Desktop clients accept any loopback port, so you don't
   register a redirect URI.
5. In AppTracker, add an inbox with **Sign in with Google**. Paste both values, keep
   host `imap.gmail.com` and port 993, and click **Save & Sign in with Google**.

> While the consent screen's publishing status is **Testing**, Google expires
> refresh tokens after 7 days, so you'd need to sign in again each week. To avoid
> that, set the app to **In production**. It doesn't need verification for your own
> use: you'll see an "unverified app" warning that you can click through.

## Microsoft 365 / Outlook.com

1. Open the [Microsoft Entra admin center](https://entra.microsoft.com/) (or Azure
   portal) → **App registrations → New registration**.
   - Supported account types: **Accounts in any organizational directory and
     personal Microsoft accounts**. AppTracker uses the `common` endpoint.
   - Redirect URI: platform **Public client/native (mobile & desktop)**, value
     `http://127.0.0.1/api/email-accounts/oauth/callback`. Microsoft ignores the
     port on loopback addresses. If the portal rejects the address, add it under
     `replyUrlsWithType` in the app's **Manifest**.
2. Under **API permissions → Add a permission**:
   - **APIs my organization uses → Office 365 Exchange Online → Delegated →
     `IMAP.AccessAsUser.All`**.
   - **Microsoft Graph → Delegated → `offline_access`**.
3. Copy the **Application (client) ID**. You don't need a client secret: leave the
   secret field empty, because public clients must not send one.
4. In AppTracker, add an inbox with **Sign in with Microsoft**, host
   `outlook.office365.com`, port 993.

For work or school accounts, an admin may need to grant consent, and IMAP has to be
enabled for the mailbox.

## Instant sync (IMAP IDLE)

Turn on **Instant sync** for an inbox, and AppTracker keeps one connection open to
its folder. It syncs as soon as the server reports new mail, rather than waiting for
the poll interval. This works with both password and OAuth sign-in. The connection
renews itself every 24 minutes and reconnects with backoff after errors. If the
server doesn't support IDLE, it checks every 5 minutes instead. The regular
scheduled poll keeps running too.
