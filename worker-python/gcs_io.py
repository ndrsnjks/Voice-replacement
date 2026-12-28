"""
Helpers for interacting with Google Cloud Storage.  These functions hide the
details of authentication and path parsing so that the pipeline code can
download and upload files with simple calls.
"""

import os
import json
from typing import Tuple

from google.cloud import storage


def parse_gs_uri(uri: str) -> Tuple[str, str]:
    """
    Split a gs:// URI into bucket and object name.
    """
    if not uri.startswith('gs://'):
        raise ValueError(f"Invalid GCS URI: {uri}")
    path = uri[len('gs://'):]
    bucket, _, object_name = path.partition('/')
    return bucket, object_name


def get_storage_client() -> storage.Client:
    """
    Create a Storage client using explicit credentials if provided via
    environment variable GCS_CREDENTIALS_JSON; otherwise rely on
    application default credentials.
    """
    credentials_json = os.environ.get('GCS_CREDENTIALS_JSON')
    project_id = os.environ.get('GCS_PROJECT')
    if credentials_json:
        return storage.Client.from_service_account_info(json.loads(credentials_json), project=project_id)
    return storage.Client(project=project_id)


def download_gsuri(gs_uri: str, local_path: str) -> None:
    """
    Download an object from GCS to a local file path.  Creates parent
    directories if necessary.
    """
    bucket_name, object_name = parse_gs_uri(gs_uri)
    client = get_storage_client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob(object_name)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    blob.download_to_filename(local_path)


def upload_file_to_gsuri(local_path: str, gs_uri: str) -> None:
    """
    Upload a local file to a gs:// URI.  Creates the bucket if it does not
    already exist (useful in development).
    """
    bucket_name, object_name = parse_gs_uri(gs_uri)
    client = get_storage_client()
    bucket = client.bucket(bucket_name)
    if not bucket.exists():
        bucket.location = os.environ.get('CLOUD_RUN_REGION', 'us-central1')
        bucket = client.create_bucket(bucket)
    blob = bucket.blob(object_name)
    blob.upload_from_filename(local_path)