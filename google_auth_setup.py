"""
Google OAuth2 Setup Helper
Run this script once to authenticate with Google and generate token.json.
Requires credentials.json from Google Cloud Console.
"""

import json
import os
import sys

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

CREDS_PATH = "credentials.json"
TOKEN_PATH = "token.json"


def main():
    if not os.path.exists(CREDS_PATH):
        print(f"Error: {CREDS_PATH} not found.")
        print()
        print("Setup steps:")
        print("1. Go to https://console.cloud.google.com/apis/credentials")
        print("2. Create a project (or select an existing one)")
        print("3. Enable the Google Sheets API and Google Drive API")
        print("4. Create an OAuth 2.0 Client ID (Application type: Desktop app)")
        print(f"5. Download the JSON and save it as '{CREDS_PATH}' in this directory")
        print("6. Re-run this script")
        sys.exit(1)

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("Installing required package...")
        os.system(f"{sys.executable} -m pip install google-auth-oauthlib")
        from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(CREDS_PATH, SCOPES)
    creds = flow.run_local_server(port=0)

    token_data = json.loads(creds.to_json())
    with open(TOKEN_PATH, "w") as f:
        json.dump(token_data, f, indent=2)

    print(f"\nAuthentication successful! Token saved to {TOKEN_PATH}")
    print("You can now run: python3 scrape_yc_w26.py")


if __name__ == "__main__":
    main()
