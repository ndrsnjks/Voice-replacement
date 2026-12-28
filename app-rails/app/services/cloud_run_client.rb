require 'googleauth'
require 'net/http'
require 'uri'
require 'json'
require 'stringio'

# CloudRunClient triggers Cloud Run Jobs via the Google Cloud Run REST API.  It
# authenticates using the service account credentials provided in
# `ENV['GCS_CREDENTIALS_JSON']` or via the default credentials of the runtime.
class CloudRunClient
  class << self
    # Kick off a Cloud Run job for the given Job record.  This method
    # constructs the request body with the job ID, phase and input URI and
    # executes it immediately.  If the API call fails, an exception is
    # raised so that the caller can update the Job with an error state.
    def start_job(job)
      # Determine environment variables.  You must set CLOUD_RUN_JOB_NAME_FULL
      # (the name of the Cloud Run Job resource, e.g.
      # `projects/your-project/locations/your-region/jobs/video-processor`),
      # CLOUD_RUN_REGION (e.g. `your-region`) and optionally
      # GCS_CREDENTIALS_JSON.
      job_name = ENV['CLOUD_RUN_JOB_NAME_FULL']
      raise 'CLOUD_RUN_JOB_NAME_FULL not configured' if job_name.blank?

      project = ENV['GCS_PROJECT']
      region = ENV['CLOUD_RUN_REGION']
      raise 'CLOUD_RUN_REGION not configured' if region.blank?

      # Prepare the request payload.  Pass environment variables for the worker.
      # Build callback URL from base URL + path to avoid Rails URL builder quirks
      # with full host strings.
      base_url = ENV.fetch('APP_BASE_URL', 'http://localhost:3000').to_s
      base_url = base_url.end_with?('/') ? base_url[0..-2] : base_url
      path = Rails.application.routes.url_helpers.job_callback_path(job)
      callback_url = base_url + path
      # If using ngrok in development, add a query parameter that instructs
      # ngrok to skip its browser warning page, which otherwise returns 403 to
      # non‑browser clients like our worker.
      if callback_url.include?('ngrok') && !callback_url.include?('_ngrok_skip_browser_warning=1')
        uri = URI(callback_url)
        # Ensure we pass a String, not an Array, to decode_www_form
        params = URI.decode_www_form(uri.query.to_s)
        params << ['_ngrok_skip_browser_warning', '1']
        uri.query = URI.encode_www_form(params)
        callback_url = uri.to_s
      end
      env = [
        { name: 'JOB_ID', value: job.id.to_s },
        { name: 'PHASE', value: job.phase },
        { name: 'INPUT_URI', value: job.input_uri },
        { name: 'RAILS_CALLBACK_URL', value: callback_url },
        { name: 'EXTRA_OPTIONS_JSON', value: JSON.generate(job.options_json) }
      ]
      # Propagate selected env vars if present so the worker has what it needs
      %w[GCS_PROJECT GCS_BUCKET JOB_CALLBACK_SIGNING_SECRET OPENAI_API_KEY ELEVENLABS_API_KEY ELEVENLABS_VOICE_ID GCS_CREDENTIALS_JSON CLOUD_RUN_REGION LOG_LLM_DEBUG TTS_PROVIDER CLEAN_TRANSCRIPT EDITED_TIMELINE_JSON].each do |key|
        env << { name: key, value: ENV[key] } if ENV[key].present?
      end

      # Cloud Run Jobs v2 requires overrides.containerOverrides[*].env
      container_override = { env: env }
      container_name = ENV['CLOUD_RUN_CONTAINER_NAME']
      container_override[:name] = container_name if container_name.present?
      body = {
        overrides: {
          containerOverrides: [container_override]
        }
      }

      # Obtain an access token using service account credentials or default credentials.
      scope = 'https://www.googleapis.com/auth/cloud-platform'
      creds = if ENV['GCS_CREDENTIALS_JSON'].present?
                Google::Auth::ServiceAccountCredentials.make_creds(json_key_io: StringIO.new(ENV['GCS_CREDENTIALS_JSON']), scope: scope)
              else
                Google::Auth.get_application_default(scope)
              end
      creds.fetch_access_token!
      token = creds.access_token

      # Construct the HTTP request.
      url = URI("https://run.googleapis.com/v2/#{job_name}:run")
      http = Net::HTTP.new(url.host, url.port)
      http.use_ssl = true
      req = Net::HTTP::Post.new(url)
      req['Authorization'] = "Bearer #{token}"
      req['Content-Type'] = 'application/json'
      # Use the JSON gem directly to avoid ActiveSupport's to_json quirks
      # (e.g., ascii_only? errors on nested arrays)
      req.body = JSON.generate(body)

      res = http.request(req)
      unless res.is_a?(Net::HTTPSuccess)
        raise "Cloud Run API call failed: #{res.code} #{res.body}"
      end
      true
    end
  end
end