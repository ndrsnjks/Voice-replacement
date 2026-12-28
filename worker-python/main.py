"""
Entry point for the Cloud Run worker.

The worker is invoked as a Cloud Run Job.  It reads configuration
from environment variables:

  JOB_ID                 – the primary key of the Job record in Rails
  PHASE                  – which phase to run (preprocess, synthesize or full)
  INPUT_URI              – gs:// URI of the input video
  RAILS_CALLBACK_URL     – URL to post status updates back to Rails
  EXTRA_OPTIONS_JSON     – JSON string of user options (voice parameters, etc.)

The worker downloads the input video from Google Cloud Storage, executes
the appropriate processing pipeline, uploads outputs back to GCS and
notifies the Rails application via an authenticated callback.
"""

import json
import os
import sys
import traceback
from typing import Dict, Any

from dotenv import load_dotenv

from pipeline import process_full, process_preprocess, process_synthesize, process_continue, process_rerun
from callbacks import send_callback

# Load environment variables from a .env file if present (useful for local
# testing).  In Cloud Run this will do nothing if the file does not exist.
load_dotenv()


def main() -> None:
    job_id = os.environ.get('JOB_ID')
    phase = os.environ.get('PHASE', 'full')
    input_uri = os.environ.get('INPUT_URI')
    callback_url = os.environ.get('RAILS_CALLBACK_URL')
    options_json = os.environ.get('EXTRA_OPTIONS_JSON', '{}')
    clean_transcript = os.environ.get('CLEAN_TRANSCRIPT', '')
    edited_timeline_json = os.environ.get('EDITED_TIMELINE_JSON', '')
    options: Dict[str, Any] = {}
    try:
        options = json.loads(options_json)
    except Exception:
        pass

    if not job_id or not input_uri or not callback_url:
        print('Missing required environment variables', file=sys.stderr)
        return

    try:
        if phase == 'preprocess':
            process_preprocess(job_id, input_uri, options, callback_url)
        elif phase == 'synthesize':
            process_synthesize(job_id, input_uri, options, callback_url)
        elif phase == 'continue':
            if not clean_transcript:
                raise ValueError('CLEAN_TRANSCRIPT environment variable is required for continue phase')
            process_continue(job_id, input_uri, options, callback_url, clean_transcript)
        elif phase == 'rerun':
            if not edited_timeline_json:
                raise ValueError('EDITED_TIMELINE_JSON environment variable is required for rerun phase')
            process_rerun(job_id, input_uri, options, callback_url, edited_timeline_json)
        else:
            process_full(job_id, input_uri, options, callback_url)
    except Exception as e:
        # If anything goes wrong, send an error callback.  Include the
        # traceback in the error_text for easier debugging.
        tb = traceback.format_exc()
        send_callback(callback_url, {
            'status': 'error',
            'error_text': f"{str(e)}\n{tb}"
        })
        # Re-raise to mark the container as failed, making it easier to see
        # errors in Cloud Run's logs.
        raise


if __name__ == '__main__':
    main()