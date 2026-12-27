"""One-time Google sign-in for Jarvis.   Run with:  python google_login.py
A browser window opens; sign in and approve. Jarvis then saves a token in data/google_token.json."""
from core import google_auth


def main():
    try:
        google_auth.client_config()
    except google_auth.GoogleNotReady as e:
        print(f"Cannot start: {e}")
        return
    print("A browser window will open. Sign in with the Google account you want Jarvis to use.")
    print("Google will show a warning that the app is not verified: that is expected, because you made the app yourself.")
    print("Click 'Advanced', then 'Go to <your app name> (unsafe)', and tick every permission box.\n")
    google_auth.login()
    print("\nDone. Google is connected. Start Jarvis with:  python main.py")


if __name__ == "__main__":
    main()
