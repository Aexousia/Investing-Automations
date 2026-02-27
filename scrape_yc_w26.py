"""
YC Winter 2026 Batch Scraper
Scrapes company and founder information from Y Combinator's directory
and saves to a Google Sheet.
"""

import csv
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

# Algolia API configuration (public search credentials from YC's website)
ALGOLIA_APP_ID = "45BWZJ1SGC"
ALGOLIA_API_KEY = (
    "ZjA3NWMwMmNhMzEwZmMxOThkZDlkMjFmNDAwNTNjNjdkZjdhNWJkOWRjMThiODQwMjUy"
    "ZTVkYjA4YjFlMmU2YnJlc3RyaWN0SW5kaWNlcz0lNUIlMjJZQ0NvbXBhbnlfcHJvZHVj"
    "dGlvbiUyMiUyQyUyMllDQ29tcGFueV9CeV9MYXVuY2hfRGF0ZV9wcm9kdWN0aW9uJTIy"
    "JTVEJnRhZ0ZpbHRlcnM9JTVCJTIyeWNkY19wdWJsaWMlMjIlNUQmYW5hbHl0aWNzVGFn"
    "cz0lNUIlMjJ5Y2RjJTIyJTVE"
)
ALGOLIA_URL = f"https://{ALGOLIA_APP_ID}-dsn.algolia.net/1/indexes/YCCompany_production/query"
ALGOLIA_HEADERS = {
    "X-Algolia-Application-Id": ALGOLIA_APP_ID,
    "X-Algolia-API-Key": ALGOLIA_API_KEY,
    "Content-Type": "application/json",
}

BATCH = "Winter 2026"
YC_BASE_URL = "https://www.ycombinator.com/companies"
HITS_PER_PAGE = 100
CSV_OUTPUT = "yc_w26_companies.csv"
SHEET_NAME = "YC Winter 2026 Companies"
MAX_WORKERS = 10
REQUEST_TIMEOUT = 30

# Google Sheets API (direct HTTP, no gspread dependency)
GOOGLE_SHEETS_API = "https://sheets.googleapis.com/v4/spreadsheets"
GOOGLE_DRIVE_API = "https://www.googleapis.com/drive/v3/files"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


def fetch_all_companies():
    """Fetch all W26 companies from Algolia API."""
    all_companies = []
    page = 0

    while True:
        payload = {
            "query": "",
            "facetFilters": [["batch:Winter 2026"]],
            "hitsPerPage": HITS_PER_PAGE,
            "page": page,
        }
        resp = requests.post(ALGOLIA_URL, headers=ALGOLIA_HEADERS, json=payload, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()

        hits = data.get("hits", [])
        all_companies.extend(hits)
        print(f"  Fetched page {page + 1}: {len(hits)} companies (total so far: {len(all_companies)})")

        if len(all_companies) >= data.get("nbHits", 0) or not hits:
            break
        page += 1

    print(f"Total companies fetched: {len(all_companies)}")
    return all_companies


def scrape_founder_info(slug):
    """Scrape founder names and LinkedIn URLs from a company's YC page."""
    url = f"{YC_BASE_URL}/{slug}"
    founders = []

    try:
        resp = requests.get(url, timeout=REQUEST_TIMEOUT, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        })
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        # Find the "Active Founders" section header
        founder_header = soup.find(string=re.compile(r"Active Founder"))
        if founder_header:
            # Navigate up to the containing page-width div
            container = founder_header.find_parent("div", class_="mx-auto")
            if container:
                # Each founder is in a ycdc-card div
                founder_cards = container.find_all("div", class_=re.compile(r"ycdc-card"))
                seen_names = set()
                for card in founder_cards:
                    # Get name from img alt attribute
                    img = card.find("img")
                    name = img["alt"].strip() if img and img.get("alt") else ""

                    # Get LinkedIn URL
                    linkedin_link = card.find("a", href=lambda h: h and "linkedin.com" in h)
                    linkedin = linkedin_link["href"] if linkedin_link else ""
                    if linkedin and not linkedin.startswith("http"):
                        linkedin = "https://" + linkedin

                    # Deduplicate (avoid double-counting from mobile/desktop views)
                    if name and name not in seen_names:
                        seen_names.add(name)
                        founders.append({"name": name, "linkedin": linkedin})
                    elif not name and linkedin:
                        founders.append({"name": "", "linkedin": linkedin})

        # Fallback: look for LinkedIn links anywhere on the page
        if not founders:
            linkedin_links = soup.find_all("a", href=re.compile(r"linkedin\.com/in/"))
            seen_hrefs = set()
            for link in linkedin_links:
                href = link["href"]
                if href in seen_hrefs:
                    continue
                seen_hrefs.add(href)
                parent = link.find_parent("div")
                name = ""
                if parent:
                    img = parent.find("img", alt=True)
                    if img:
                        name = img["alt"].strip()
                founders.append({"name": name, "linkedin": href})

    except requests.RequestException as e:
        print(f"  Warning: Failed to scrape {url}: {e}")

    return founders


def process_company(company):
    """Process a single company: extract basic info and scrape founder details."""
    name = company.get("name", "")
    website = company.get("website", "")
    slug = company.get("slug", "")
    yc_url = f"{YC_BASE_URL}/{slug}"
    one_liner = company.get("one_liner", "")
    industries = ", ".join(company.get("industries", []))
    tags = ", ".join(company.get("tags", []))
    space = one_liner or industries or tags

    # Scrape founder info from the company page
    founders = scrape_founder_info(slug)

    # Pad founders to exactly 3 slots
    while len(founders) < 3:
        founders.append({"name": "", "linkedin": ""})

    return {
        "company_name": name,
        "company_url": website,
        "yc_page": yc_url,
        "founder_1_name": founders[0]["name"],
        "founder_2_name": founders[1]["name"],
        "founder_3_name": founders[2]["name"],
        "founder_1_linkedin": founders[0]["linkedin"],
        "founder_2_linkedin": founders[1]["linkedin"],
        "founder_3_linkedin": founders[2]["linkedin"],
        "space": space,
    }


def save_to_csv(rows):
    """Save data to CSV file."""
    headers = [
        "Company Name",
        "Company URL",
        "YC Page of Company",
        "Founder Name - 1",
        "Founder Name - 2",
        "Founder Name - 3",
        "LinkedIn of Founder Name - 1",
        "LinkedIn of Founder Name - 2",
        "LinkedIn of Founder Name - 3",
        "Space in which the founder is building",
    ]

    with open(CSV_OUTPUT, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([
                row["company_name"],
                row["company_url"],
                row["yc_page"],
                row["founder_1_name"],
                row["founder_2_name"],
                row["founder_3_name"],
                row["founder_1_linkedin"],
                row["founder_2_linkedin"],
                row["founder_3_linkedin"],
                row["space"],
            ])

    print(f"CSV saved to {CSV_OUTPUT}")


def _load_google_credentials():
    """Load Google OAuth2 credentials from token.json, refreshing if needed."""
    token_path = "token.json"
    creds_path = "credentials.json"

    if not os.path.exists(token_path):
        if not os.path.exists(creds_path):
            print("\nGoogle Sheets Setup Required:")
            print("1. Go to https://console.cloud.google.com/apis/credentials")
            print("2. Create an OAuth 2.0 Client ID (Desktop application)")
            print(f"3. Download the JSON and save it as '{creds_path}' in this directory")
            print("4. Enable the Google Sheets API and Google Drive API")
            print("5. Run: python3 google_auth_setup.py")
            print(f"\nData has been saved to {CSV_OUTPUT} in the meantime.")
            return None
        print(f"\nNo token.json found. Run: python3 google_auth_setup.py")
        return None

    with open(token_path, "r") as f:
        token_data = json.load(f)

    access_token = token_data.get("token")
    refresh_token = token_data.get("refresh_token")
    client_id = token_data.get("client_id")
    client_secret = token_data.get("client_secret")

    # Try to use the existing access token, refresh if it fails
    test_resp = requests.get(
        "https://www.googleapis.com/oauth2/v1/tokeninfo",
        params={"access_token": access_token},
        timeout=10,
    )

    if test_resp.status_code != 200 and refresh_token and client_id and client_secret:
        # Refresh the token
        refresh_resp = requests.post(GOOGLE_TOKEN_URL, data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }, timeout=10)

        if refresh_resp.status_code == 200:
            new_token = refresh_resp.json()
            token_data["token"] = new_token["access_token"]
            access_token = new_token["access_token"]
            with open(token_path, "w") as f:
                json.dump(token_data, f)
        else:
            print("Failed to refresh Google token. Re-run: python3 google_auth_setup.py")
            return None

    return access_token


def save_to_google_sheet(rows):
    """Save data to a Google Sheet using the Sheets API directly."""
    access_token = _load_google_credentials()
    if not access_token:
        return None

    auth_headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }

    # Create a new spreadsheet
    create_payload = {
        "properties": {"title": SHEET_NAME},
        "sheets": [{
            "properties": {
                "title": "Companies",
                "gridProperties": {"frozenRowCount": 1},
            }
        }],
    }

    resp = requests.post(GOOGLE_SHEETS_API, headers=auth_headers, json=create_payload, timeout=30)
    if resp.status_code != 200:
        print(f"Failed to create Google Sheet: {resp.status_code} {resp.text[:200]}")
        return None

    spreadsheet = resp.json()
    spreadsheet_id = spreadsheet["spreadsheetId"]
    sheet_url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}"
    print(f"Created Google Sheet: {sheet_url}")

    # Prepare all data
    headers = [
        "Company Name",
        "Company URL",
        "YC Page of Company",
        "Founder Name - 1",
        "Founder Name - 2",
        "Founder Name - 3",
        "LinkedIn of Founder Name - 1",
        "LinkedIn of Founder Name - 2",
        "LinkedIn of Founder Name - 3",
        "Space in which the founder is building",
    ]

    all_values = [headers]
    for row in rows:
        all_values.append([
            row["company_name"],
            row["company_url"],
            row["yc_page"],
            row["founder_1_name"],
            row["founder_2_name"],
            row["founder_3_name"],
            row["founder_1_linkedin"],
            row["founder_2_linkedin"],
            row["founder_3_linkedin"],
            row["space"],
        ])

    # Write data to the sheet
    update_url = f"{GOOGLE_SHEETS_API}/{spreadsheet_id}/values/Companies!A1?valueInputOption=RAW"
    update_payload = {
        "range": "Companies!A1",
        "majorDimension": "ROWS",
        "values": all_values,
    }

    resp = requests.put(update_url, headers=auth_headers, json=update_payload, timeout=30)
    if resp.status_code != 200:
        print(f"Failed to write data: {resp.status_code} {resp.text[:200]}")
        return None

    print(f"Wrote {len(rows)} rows to Google Sheet")

    # Format header row (bold)
    format_url = f"{GOOGLE_SHEETS_API}/{spreadsheet_id}:batchUpdate"
    format_payload = {
        "requests": [
            {
                "repeatCell": {
                    "range": {
                        "sheetId": 0,
                        "startRowIndex": 0,
                        "endRowIndex": 1,
                    },
                    "cell": {
                        "userEnteredFormat": {
                            "textFormat": {"bold": True},
                            "backgroundColor": {"red": 0.9, "green": 0.9, "blue": 0.9},
                        }
                    },
                    "fields": "userEnteredFormat(textFormat,backgroundColor)",
                }
            },
            {
                "autoResizeDimensions": {
                    "dimensions": {
                        "sheetId": 0,
                        "dimension": "COLUMNS",
                        "startIndex": 0,
                        "endIndex": 10,
                    }
                }
            },
        ]
    }

    requests.post(format_url, headers=auth_headers, json=format_payload, timeout=30)

    print(f"\nGoogle Sheet: {sheet_url}")
    return sheet_url


def main():
    print("=" * 60)
    print(f"YC {BATCH} Batch Scraper")
    print("=" * 60)

    # Step 1: Fetch all companies from Algolia
    print("\n[1/3] Fetching companies from YC directory...")
    companies = fetch_all_companies()

    # Step 2: Scrape founder info for each company (with concurrency)
    print(f"\n[2/3] Scraping founder info for {len(companies)} companies...")
    rows = []
    completed = 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_company = {
            executor.submit(process_company, c): c for c in companies
        }

        for future in as_completed(future_to_company):
            result = future.result()
            rows.append(result)
            completed += 1
            if completed % 20 == 0 or completed == len(companies):
                print(f"  Progress: {completed}/{len(companies)} companies processed")

    # Sort by company name for consistent output
    rows.sort(key=lambda x: x["company_name"].lower())

    # Step 3: Save results
    print(f"\n[3/3] Saving results...")
    save_to_csv(rows)
    sheet_url = save_to_google_sheet(rows)

    print("\n" + "=" * 60)
    print("Scraping complete!")
    print(f"  Companies: {len(rows)}")
    print(f"  CSV: {CSV_OUTPUT}")
    if sheet_url:
        print(f"  Google Sheet: {sheet_url}")
    else:
        print(f"  Google Sheet: Not configured (see setup instructions above)")
    print("=" * 60)


if __name__ == "__main__":
    main()
