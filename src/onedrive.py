"""
onedrive.py — MSAL authentication and Microsoft Graph API integration.

Handles user login, token acquisition, and file uploads to OneDrive.
"""

from __future__ import annotations

import json
from pathlib import Path

import msal
import requests

from config import (
    AZURE_AUTHORITY,
    GRAPH_API_BASE,
    GRAPH_SCOPES,
    DEFAULT_AZURE_CLIENT_ID,
    CONFIG_DIR,
    CONFIG_FILE,
)


class OneDriveClient:
    """Client for OneDrive authentication and file operations."""

    def __init__(self, client_id: str | None = None):
        """
        Initialize OneDrive client.

        Parameters
        ----------
        client_id : str, optional
            Azure AD application client ID. Uses default if None.
        """
        self.client_id = client_id or DEFAULT_AZURE_CLIENT_ID
        self.app = msal.PublicClientApplication(
            client_id=self.client_id,
            authority=AZURE_AUTHORITY,
        )
        self.access_token = None
        self.account = None

    def authenticate_interactive(self) -> bool:
        """
        Authenticate user interactively (opens browser).

        Returns
        -------
        bool
            True if authentication succeeded, False otherwise.
        """
        try:
            result = self.app.acquire_token_interactive(scopes=GRAPH_SCOPES)

            if "access_token" in result:
                self.access_token = result["access_token"]
                self.account = result.get("account")
                return True
            else:
                print(f"Auth error: {result.get('error_description')}")
                return False

        except Exception as e:
            print(f"Authentication failed: {e}")
            return False

    def authenticate_silent(self) -> bool:
        """
        Try silent authentication using cached token.

        Returns
        -------
        bool
            True if silent auth succeeded, False otherwise.
        """
        try:
            accounts = self.app.get_accounts()
            if not accounts:
                return False

            result = self.app.acquire_token_silent(GRAPH_SCOPES, account=accounts[0])

            if "access_token" in result:
                self.access_token = result["access_token"]
                self.account = accounts[0]
                return True
            else:
                return False

        except Exception as e:
            print(f"Silent auth failed: {e}")
            return False

    def is_authenticated(self) -> bool:
        """Check if client has valid access token."""
        return self.access_token is not None

    def upload_file(
        self,
        local_path: str | Path,
        onedrive_folder: str = "BatterySOH",
        overwrite: bool = True,
    ) -> bool:
        """
        Upload a file to OneDrive.

        Parameters
        ----------
        local_path : str or Path
            Local file path to upload
        onedrive_folder : str
            OneDrive folder path (e.g., "BatterySOH" or "BatterySOH/Reports")
        overwrite : bool
            If True, overwrite existing file on OneDrive

        Returns
        -------
        bool
            True if upload succeeded, False otherwise.
        """
        if not self.is_authenticated():
            print("Not authenticated. Please sign in first.")
            return False

        try:
            local_path = Path(local_path)
            if not local_path.exists():
                print(f"File not found: {local_path}")
                return False

            filename = local_path.name
            upload_url = (
                f"{GRAPH_API_BASE}/me/drive/root:/{onedrive_folder}/{filename}:/content"
            )

            with open(local_path, "rb") as f:
                data = f.read()

            headers = {
                "Authorization": f"Bearer {self.access_token}",
                "Content-Type": "application/octet-stream",
            }

            params = {}
            if not overwrite:
                params["@microsoft.graph.conflictBehavior"] = "rename"

            resp = requests.put(upload_url, headers=headers, data=data, params=params)
            resp.raise_for_status()

            print(f"Uploaded {filename} to OneDrive/{onedrive_folder}")
            return True

        except requests.HTTPError as e:
            print(f"Upload failed: {e.response.status_code} — {e.response.text}")
            return False
        except Exception as e:
            print(f"Upload error: {e}")
            return False

    def upload_batch(
        self,
        file_paths: list[str | Path],
        onedrive_folder: str = "BatterySOH",
    ) -> dict[str, bool]:
        """
        Upload multiple files to OneDrive.

        Parameters
        ----------
        file_paths : list[str or Path]
            List of local file paths to upload
        onedrive_folder : str
            OneDrive folder path

        Returns
        -------
        dict[str, bool]
            {filename: success} mapping for each file
        """
        results = {}
        for file_path in file_paths:
            results[str(file_path)] = self.upload_file(file_path, onedrive_folder)
        return results


def load_config() -> dict:
    """
    Load application configuration from disk.

    Returns
    -------
    dict
        Configuration dict (may be empty if file not found)
    """
    config_path = Path(CONFIG_DIR).expanduser() / CONFIG_FILE
    if config_path.exists():
        with open(config_path) as f:
            return json.load(f)
    return {}


def save_config(config: dict) -> None:
    """
    Save application configuration to disk.

    Parameters
    ----------
    config : dict
        Configuration dict to save
    """
    config_dir = Path(CONFIG_DIR).expanduser()
    config_dir.mkdir(parents=True, exist_ok=True)
    config_path = config_dir / CONFIG_FILE
    with open(config_path, "w") as f:
        json.dump(config, f, indent=2)
