# Connecting Jarvis to Gmail and Google Calendar (one time, about 15 minutes, free)

Jarvis uses its own small "app" in your own Google account. Nobody else can use it, and Google never charges for this.
Google renames menu items now and then. If a label below does not match exactly, look for the closest one.

## What Jarvis will be allowed to do
- Read and search your email, and send email (Jarvis always asks you first).
- See your calendar, and create, change or delete events (Jarvis always asks you first).
- It can NOT delete or move email, and it cannot change your account settings.
You can take the access away at any time at https://myaccount.google.com/permissions

## Steps
1. Open https://console.cloud.google.com and sign in with the Google account you want Jarvis to use.
2. Top bar, project picker -> **New project** -> name it `Jarvis` -> **Create**. Make sure it is the selected project.
3. Menu -> **APIs & Services** -> **Library**. Search **Gmail API** -> **Enable**. Then search **Google Calendar API** -> **Enable**.
4. Menu -> **APIs & Services** -> **OAuth consent screen** (it may be called **Google Auth Platform**). Click **Get started**:
   - App name: `Jarvis`; User support email: your email.
   - Audience: **External**. Contact email: your email. Agree to the policy and **Create**.
5. Open **Data Access** (or **Scopes**) -> **Add or remove scopes**. In the box for manually adding scopes, paste these four, one per line, then **Add to table** and **Update**, then **Save**:
   ```
   https://www.googleapis.com/auth/gmail.readonly
   https://www.googleapis.com/auth/gmail.send
   https://www.googleapis.com/auth/calendar.readonly
   https://www.googleapis.com/auth/calendar.events
   ```
6. Open **Audience**. Under **Publishing status** click **Publish app** -> **Confirm**, so it says **In production**.
   (If it stays on "Testing", Google may make your sign-in expire every 7 days. You would then just re-run step 9.
   If you prefer to stay on Testing, add your own email under **Test users**.)
7. Open **Clients** -> **Create client** -> Application type **Desktop app** -> name `Jarvis` -> **Create**.
   A box shows a **Client ID** and a **Client secret**. Keep it open.
8. Open `C:\Dev\jarvis\.env` in Notepad and add these two lines (no quotes, no spaces), using your values:
   ```
   GOOGLE_CLIENT_ID=your-client-id
   GOOGLE_CLIENT_SECRET=your-client-secret
   ```
   Do not paste these into a chat. Save the file.
9. In PowerShell:
   ```
   cd C:\Dev\jarvis
   .\.venv\Scripts\Activate.ps1
   python google_login.py
   ```
   A browser opens. Choose your account. Google says **"Google hasn't verified this app"**: that is expected, because you
   made the app yourself. Click **Advanced** -> **Go to Jarvis (unsafe)**. Tick **every** permission box, then **Continue**.
   When the terminal says "Done", start Jarvis with `python main.py` and type `/google`.

## Keep in mind
- `data\google_token.json` is the key to your mail. It stays on this PC (it is not in git). Do not share it.
- If Jarvis ever says the Google sign-in expired, run `python google_login.py` again and restart Jarvis.
