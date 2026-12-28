import hashlib
import hmac
import json
import os
from typing import Dict, Any, Optional

import requests


def send_callback(callback_url: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Send a JSON payload back to the Rails application.  A HMAC signature
    (sha256) is included in the `X-Job-Signature` header to authenticate
    the request.  If JOB_CALLBACK_SIGNING_SECRET is not set, no signature
    header is added.

    :param callback_url: The URL to post to (e.g. http://localhost:3000/jobs/1/callback)
    :param payload: A dictionary that will be serialised to JSON
    """
    secret = os.environ.get('JOB_CALLBACK_SIGNING_SECRET', '')
    body = json.dumps(payload)
    headers = {'Content-Type': 'application/json'}
    # When developing with ngrok, add a header to bypass the browser warning
    # page which otherwise returns HTTP 403 to non-browser clients.
    try:
        if 'ngrok' in callback_url:
            headers['ngrok-skip-browser-warning'] = 'true'
    except Exception:
        pass
    if secret:
        sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        headers['X-Job-Signature'] = 'sha256=' + sig
    try:
        resp = requests.post(callback_url, headers=headers, data=body, timeout=60)
        resp.raise_for_status()
        try:
            return resp.json()
        except Exception:
            return None
    except Exception as exc:
        # Log errors but do not raise – we don't want to fail the job just
        # because the callback fails.  The error will be visible in Cloud Run
        # logs and Rails will eventually mark the job as timed out if no
        # callback arrives.
        print(f"Callback failed: {exc}")
        return None
