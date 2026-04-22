import os
import time
import requests

# =======================================================================
# Configuration
# =======================================================================
# Replace this with your actual Cesium ion Access Token.
# Ensure the token has `assets:read`, `archives:read`, and `archives:write` scopes.
ACCESS_TOKEN = 'YOUR_CESIUM_ION_ACCESS_TOKEN'
BASE_URL = 'https://api.cesium.com/v1'

HEADERS = {
    'Authorization': f'Bearer {ACCESS_TOKEN}'
}

def list_assets():
    """Fetches all assets available in your Cesium ion account."""
    print("Fetching assets list...")
    url = f"{BASE_URL}/assets"
    assets = []
    
    while url:
        response = requests.get(url, headers=HEADERS)
        if response.status_code != 200:
            print(f"Error fetching assets: {response.text}")
            break
            
        data = response.json()
        items = data.get('items', [])
        assets.extend(items)
        
        # Handle pagination if you have many assets
        url = None
        links = data.get('links', {})
        if 'next' in links:
             # Some APIs provide full URL, some provide relative. Handling both.
             next_link = links['next']
             if next_link.startswith('http'):
                 url = next_link
             else:
                 # It usually provides something like ?page=2
                 url = f"{BASE_URL}/assets{next_link}" if next_link.startswith('/') else f"{BASE_URL}/assets?{next_link}"
            
    return assets

def create_archive(asset_id):
    """Initiates the creation of an archive (ZIP) for a specific asset."""
    print(f"Creating archive for asset {asset_id}...")
    url = f"{BASE_URL}/assets/{asset_id}/archives"
    response = requests.post(url, headers=HEADERS)
    
    if response.status_code in [200, 201, 202]:
        return response.json().get('id')
    else:
        print(f"  Failed to create archive. It might be an Asset Depot item (which cannot be downloaded) or you may lack permissions.")
        print(f"  Response: {response.status_code} - {response.text}")
        return None

def check_archive_status(archive_id):
    """Checks the current status of the archive creation."""
    url = f"{BASE_URL}/archives/{archive_id}"
    response = requests.get(url, headers=HEADERS)
    if response.status_code == 200:
        return response.json()
    else:
        print(f"  Failed to check archive status: {response.status_code} - {response.text}")
        return None

def download_archive(archive_id, filename):
    """Downloads the completed archive to the local disk."""
    print(f"Downloading archive to {filename}...")
    url = f"{BASE_URL}/archives/{archive_id}/download"
    response = requests.get(url, headers=HEADERS, stream=True)
    
    if response.status_code == 200:
        # Get total file size if provided
        total_size = int(response.headers.get('content-length', 0))
        downloaded_size = 0
        
        with open(filename, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    downloaded_size += len(chunk)
                    # Optional: Print simple progress
                    if total_size > 0 and downloaded_size % (1024 * 1024 * 10) < 8192: # Print roughly every 10MB
                        print(f"  Downloaded {downloaded_size / (1024 * 1024):.1f} MB of {total_size / (1024 * 1024):.1f} MB...")
                        
        print(f"Download complete: {filename}")
    else:
        print(f"  Failed to download archive {archive_id}: {response.status_code} - {response.text}")

def main():
    if ACCESS_TOKEN == 'YOUR_CESIUM_ION_ACCESS_TOKEN':
        print("ERROR: Please replace 'YOUR_CESIUM_ION_ACCESS_TOKEN' with your actual Cesium ion access token.")
        print("You can create an access token in your Cesium ion dashboard with `assets:read`, `archives:read`, and `archives:write` scopes.")
        return

    # Create a directory to store downloaded archives
    os.makedirs('downloads', exist_ok=True)

    assets = list_assets()
    print(f"Found {len(assets)} assets in total.\n")

    for asset in assets:
        asset_id = asset['id']
        asset_name = asset.get('name', f'asset_{asset_id}')
        
        # Clean filename to be safe for file system
        safe_name = "".join([c for c in asset_name if c.isalnum() or c in (' ', '-', '_')]).strip()
        safe_name = safe_name.replace(' ', '_')
        filename = f"downloads/{safe_name}_{asset_id}.zip"
        
        print(f"--------------------------------------------------")
        print(f"Processing Asset: {asset_name} (ID: {asset_id})")
        
        if os.path.exists(filename):
            print(f"  File {filename} already exists. Skipping.")
            continue
            
        archive_id = create_archive(asset_id)
        
        if archive_id:
            print(f"  Archive ID: {archive_id}")
            while True:
                status_info = check_archive_status(archive_id)
                if not status_info:
                    break
                    
                status = status_info.get('status')
                
                if status == 'COMPLETED':
                    print("  Archive status: COMPLETED")
                    download_archive(archive_id, filename)
                    break
                elif status == 'ERROR':
                    print(f"  Archive creation failed for asset {asset_id}.")
                    break
                else:
                    # Status is likely 'IN_PROGRESS'
                    print(f"  Archive status: {status}... waiting 10 seconds.")
                    time.sleep(10)

if __name__ == '__main__':
    main()
