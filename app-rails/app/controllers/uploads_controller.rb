require 'google/cloud/storage'

class UploadsController < ApplicationController
  # The root page renders JSON (no layout), so there is no CSRF meta tag to
  # read from the DOM. Allow this JSON POST without CSRF for easier testing
  # while still requiring authentication via session.
  skip_forgery_protection only: :presign
  # Guests must be able to upload only after sign-in; presign requires auth
  before_action :authenticate_user!
  # POST /uploads/presign
  # Returns a signed URL that the client can use to upload a file directly to
  # Google Cloud Storage.  The request must include a `filename` and
  # `content_type`.  The response includes the `upload_url` and the
  # `input_uri` (gs:// path) that should be submitted when creating a Job.
  def presign
    permitted = params.require(:upload).permit(:filename, :content_type)
    filename = permitted[:filename]
    content_type = permitted[:content_type]
    if filename.blank? || content_type.blank?
      return render json: { error: 'filename and content_type are required' }, status: :unprocessable_entity
    end

    # Generate a random object name in the configured bucket.  Prefix with
    # `uploads/` to avoid clutter at the bucket root.
    timestamp = Time.now.utc.strftime('%Y%m%dT%H%M%S')
    object_name = "uploads/#{SecureRandom.uuid}-#{timestamp}-#{filename}"
    bucket_name = ENV['GCS_BUCKET']
    project_id = ENV['GCS_PROJECT']
    credentials = ENV['GCS_CREDENTIALS_JSON']
    storage = if credentials.present?
                Google::Cloud::Storage.new(project_id: project_id, credentials: JSON.parse(credentials))
              else
                Google::Cloud::Storage.new(project_id: project_id)
              end
    bucket = storage.bucket(bucket_name)
    unless bucket
      return render json: { error: 'Configured GCS bucket not found' }, status: :service_unavailable
    end
    # google-cloud-storage expects `expires` as an integer number of seconds,
    # not a TimeWithZone. Use 600 seconds (10 minutes).
    url = bucket.signed_url object_name, method: 'PUT', content_type: content_type, expires: 600
    input_uri = "gs://#{bucket_name}/#{object_name}"
    render json: { upload_url: url, input_uri: input_uri }
  end
end