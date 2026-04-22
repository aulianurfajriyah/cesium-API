import os
import time
import requests

# =======================================================================
# Configuration
# =======================================================================
# Replace this with your actual Cesium ion Access Token.
# Ensure the token has `assets:read`, `assets:write`, `archives:read`,
# and `archives:write` scopes.
ACCESS_TOKEN = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJqdGkiOiJkYTdjOGE1Zi0wZjUxLTRiOTMtYjUzMi03Yjk5ZDkwZWI4ZTYiLCJpZCI6MzEyMjY3LCJpYXQiOjE3NzY4NDI2Nzd9.gkzPaScwaTygN-B8RZgpjNNyTy12LXuEhpdfew1Ztuo'
BASE_URL = 'https://api.cesium.com/v1'

HEADERS = {
    'Authorization': f'Bearer {ACCESS_TOKEN}'
}
JSON_HEADERS = {
    'Authorization': f'Bearer {ACCESS_TOKEN}',
    'Content-Type': 'application/json'
}

# Max seconds to wait for an archive to be ready before giving up
ARCHIVE_TIMEOUT_SECONDS = 300  # 5 minutes
POLL_INTERVAL_SECONDS = 5
# HTTP request timeout (connect, read) in seconds
REQUEST_TIMEOUT = (15, 120)  # 15s connect, 120s read


def list_assets():
    """Fetches all assets available in your Cesium ion account."""
    print("Fetching assets list...")
    url = f"{BASE_URL}/assets"
    assets = []

    while url:
        try:
            response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        except requests.exceptions.Timeout:
            print("  Timeout while fetching assets list. Check your network.")
            break
        except requests.exceptions.RequestException as e:
            print(f"  Network error: {e}")
            break
        if response.status_code != 200:
            print(f"Error fetching assets: {response.text}")
            break

        data = response.json()
        items = data.get('items', [])
        assets.extend(items)

        # Handle pagination
        url = None
        links = data.get('links', {})
        if 'next' in links:
            next_link = links['next']
            if next_link.startswith('http'):
                url = next_link
            else:
                url = f"{BASE_URL}/assets{next_link}" if next_link.startswith('/') else f"{BASE_URL}/assets?{next_link}"

    return assets


def enable_download(asset_id, asset_name):
    """
    Enables the 'Make available for download' toggle on an asset.
    This corresponds to PATCH /v1/assets/{id} with exportable=true.
    """
    url = f"{BASE_URL}/assets/{asset_id}"
    response = requests.patch(url, headers=JSON_HEADERS, json={"exportable": True}, timeout=REQUEST_TIMEOUT)
    if response.status_code in [200, 204]:
        print(f"  ✓ 'Make available for download' enabled for: {asset_name}")
        return True
    else:
        print(f"  ✗ Could not enable download for asset {asset_id}: {response.status_code} - {response.text}")
        return False


def get_existing_archive(asset_id):
    """Checks if an archive already exists for the given asset."""
    url = f"{BASE_URL}/assets/{asset_id}/archives"
    try:
        response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        if response.status_code == 200:
            items = response.json().get('items', [])
            if items:
                # Return the most recent archive (usually just one)
                return items[0].get('id')
    except Exception as e:
        print(f"  Warning: Could not check for existing archives: {e}")
    return None


def create_archive(asset_id):
    """Initiates the creation of an archive (ZIP) for a specific asset, or reuses an existing one."""
    
    # First, check if an archive already exists to avoid 400 error
    existing_id = get_existing_archive(asset_id)
    if existing_id:
        print(f"  Found existing archive (ID: {existing_id}). Reusing it.")
        return existing_id

    print(f"  Creating new archive...")
    url = f"{BASE_URL}/assets/{asset_id}/archives"
    response = requests.post(url, headers=JSON_HEADERS, json={"format": "ZIP"}, timeout=REQUEST_TIMEOUT)

    if response.status_code in [200, 201, 202]:
        archive_id = response.json().get('id')
        print(f"  Archive queued (ID: {archive_id})")
        return archive_id
    elif response.status_code == 400 and "already exists" in response.text:
        # Fallback in case of race condition
        existing_id = get_existing_archive(asset_id)
        if existing_id:
            return existing_id
    
    print(f"  ✗ Failed to create archive.")
    print(f"    Status: {response.status_code}")
    print(f"    Response: {response.text}")
    print(f"    Hint: Make sure your token has 'archives:write' scope.")
    return None


def wait_for_archive(archive_id, asset_name):
    """
    Polls archive status until COMPLETED, ERROR, or timeout.
    Returns True if archive is ready, False otherwise.
    """
    url = f"{BASE_URL}/archives/{archive_id}"
    elapsed = 0
    print(f"  Waiting for archive to be ready (max {ARCHIVE_TIMEOUT_SECONDS}s)...", end='', flush=True)

    while elapsed < ARCHIVE_TIMEOUT_SECONDS:
        response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        if response.status_code != 200:
            print(f"\n  ✗ Failed to check archive status: {response.status_code} - {response.text}")
            return False

        data = response.json()
        status = data.get('status', 'UNKNOWN')

        if status == 'COMPLETE':
            print(f"\n  ✓ Archive ready!")
            return True
        elif status == 'ERROR':
            print(f"\n  ✗ Archive creation failed on Cesium side for: {asset_name}")
            return False
        else:
            # Still in progress
            print('.', end='', flush=True)
            time.sleep(POLL_INTERVAL_SECONDS)
            elapsed += POLL_INTERVAL_SECONDS

    print(f"\n  ✗ Timed out after {ARCHIVE_TIMEOUT_SECONDS}s waiting for archive.")
    return False


def download_archive(archive_id, filename):
    """
    Downloads the completed archive to local disk with progress.
    The /download endpoint redirects to a short-lived S3 pre-signed URL,
    so we request it right before streaming to ensure the URL is fresh.
    """
    print(f"  Downloading → {filename}")
    # Request just-in-time to get a fresh pre-signed S3 redirect URL
    url = f"{BASE_URL}/archives/{archive_id}/download"
    # Use a long read timeout for the streaming download (1 hour)
    download_timeout = (15, 3600)
    response = requests.get(url, headers=HEADERS, stream=True,
                            timeout=download_timeout, allow_redirects=True)

    if response.status_code == 200:
        total_size = int(response.headers.get('content-length', 0))
        downloaded_size = 0
        ten_mb = 1024 * 1024 * 10

        with open(filename, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    downloaded_size += len(chunk)
                    if total_size > 0 and downloaded_size % ten_mb < 8192:
                        pct = downloaded_size / total_size * 100
                        print(f"    {downloaded_size / (1024*1024):.1f} MB / {total_size / (1024*1024):.1f} MB ({pct:.0f}%)")

        print(f"  ✓ Download complete: {filename}")
        return True
    else:
        print(f"  ✗ Failed to download archive {archive_id}: {response.status_code} - {response.text}")
        return False


def main():
    if ACCESS_TOKEN == 'YOUR_CESIUM_ION_ACCESS_TOKEN':
        print("ERROR: Please replace 'YOUR_CESIUM_ION_ACCESS_TOKEN' with your actual token.")
        print("Token needs scopes: assets:read, assets:write, archives:read, archives:write")
        return

    os.makedirs('downloads', exist_ok=True)

    assets = list_assets()
    print(f"Found {len(assets)} assets total.\n")

    skipped = []
    failed = []
    downloaded = []

    for asset in assets:
        asset_id   = asset['id']
        asset_name = asset.get('name', f'asset_{asset_id}')
        status     = asset.get('status', 'UNKNOWN')
        archivable = asset.get('archivable', False)
        exportable = asset.get('exportable', False)

        print(f"{'='*55}")
        print(f"Asset: {asset_name} (ID: {asset_id})")
        print(f"  Status: {status} | Archivable: {archivable} | Exportable: {exportable}")

        # Skip Cesium depot / non-archivable assets
        if not archivable:
            print(f"  → Skip: not archivable (depot item or external tileset).")
            skipped.append(asset_name)
            continue

        # Skip assets with errors or not yet complete
        if status != 'COMPLETE':
            print(f"  → Skip: status is '{status}' (need COMPLETE).")
            skipped.append(asset_name)
            continue

        # Safe filename
        safe_name = "".join(c for c in asset_name if c.isalnum() or c in (' ', '-', '_')).strip()
        safe_name = safe_name.replace(' ', '_') or f'asset_{asset_id}'
        filename  = f"downloads/{safe_name}_{asset_id}.zip"

        if os.path.exists(filename):
            print(f"  → Skip: already downloaded at {filename}.")
            skipped.append(asset_name)
            continue

        # Step 1: Enable "Make available for download" if not already on
        if not exportable:
            print(f"  'Make available for download' is OFF — enabling it via API...")
            if not enable_download(asset_id, asset_name):
                print(f"  → Skip: could not enable download. Check token has 'assets:write' scope.")
                failed.append(asset_name)
                continue

        # Step 2: Create the archive
        archive_id = create_archive(asset_id)
        if not archive_id:
            failed.append(asset_name)
            continue

        # Step 3: Wait for archive to be ready
        if not wait_for_archive(archive_id, asset_name):
            failed.append(asset_name)
            continue

        # Step 4: Download
        if download_archive(archive_id, filename):
            downloaded.append(asset_name)
        else:
            failed.append(asset_name)

    # Summary
    print(f"\n{'='*55}")
    print(f"SUMMARY")
    print(f"  Downloaded : {len(downloaded)}")
    print(f"  Skipped    : {len(skipped)}")
    print(f"  Failed     : {len(failed)}")
    if downloaded:
        print(f"\n  Files saved in: ./downloads/")
    if failed:
        print(f"\n  Failed assets: {', '.join(failed)}")


if __name__ == '__main__':
    main()
