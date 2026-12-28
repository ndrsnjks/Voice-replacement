require 'google/cloud/storage'
require 'json'

# GcsSigner generates signed URLs for downloading objects from Google Cloud
# Storage.  It encapsulates the details of retrieving credentials and signing
# requests.  Signed URLs should be short‑lived (e.g. 10 minutes) to
# minimise risk of misuse.
class GcsSigner
  class << self
    # Sign a Google Cloud Storage object for HTTP GET.  Pass the gs:// URI and
    # the expiry duration in seconds.  Returns the full HTTPS URL.
    def sign_download(gs_uri, expires_in: 600)
      bucket_name, object_name = parse_gs_uri(gs_uri)
      project = ENV['GCS_PROJECT']
      credentials_json = ENV['GCS_CREDENTIALS_JSON']
      storage = if credentials_json.present?
                  Google::Cloud::Storage.new(project_id: project, credentials: JSON.parse(credentials_json))
                else
                  Google::Cloud::Storage.new(project_id: project)
                end
      bucket = storage.bucket(bucket_name)
      file = bucket.file(object_name)
      raise "Object not found: #{gs_uri}" unless file
      # Force browser download with Content-Disposition: attachment
      file.signed_url method: 'GET', expires: expires_in, query: { 'response-content-disposition' => 'attachment' }
    end

    private

    # Parse a gs:// URI into bucket and object components.
    def parse_gs_uri(uri)
      uri = uri.sub('gs://', '')
      parts = uri.split('/', 2)
      [parts[0], parts[1]]
    end
  end
end