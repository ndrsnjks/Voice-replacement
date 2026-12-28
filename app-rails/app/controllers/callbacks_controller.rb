class CallbacksController < ActionController::API
  # ActionController::API does not include forgery protection by default.
  # Include it explicitly so we can set a null session strategy.
  include ActionController::RequestForgeryProtection
  # Disable CSRF since the Cloud Run worker is not a browser.
  protect_from_forgery with: :null_session

  # POST /jobs/:id/callback
  # Receives status updates from the Cloud Run worker.  The worker sends
  # a JSON payload with status, output_uri and artifacts_json.  We verify
  # authenticity using an HMAC signature in the `X-Job-Signature` header.
  def update
    job = Job.find(params[:id])
    secret = ENV['JOB_CALLBACK_SIGNING_SECRET']
    signature = request.headers['X-Job-Signature']
    body = request.body.read
    unless valid_signature?(body, signature, secret)
      return render json: { error: 'Invalid signature' }, status: :unauthorized
    end

    data = JSON.parse(body) rescue {}
    status = data['status']&.to_sym
    # Handle lightweight preflight minutes check before any heavy work.
    if status == :preflight
      minutes_needed = data['minutes_needed'].to_i
      # Compare seconds balance to minutes*60; do not reserve/decrement here.
      ok = minutes_needed > 0 && job.user.credits >= (minutes_needed * 60)
      return render json: { ok: ok }
    end
    
    # Handle continue_processing status for transcript review workflow
    if status == :continue_processing
      clean_transcript = data['clean_transcript']
      if clean_transcript.present?
        job.update!(clean_transcript: clean_transcript)
      end
      # Resume processing by updating status back to running
      job.update!(status: 'running')
      return render json: { message: 'processing resumed' }
    end
    
    output_uri = data['output_uri']
    # Ensure a non‑nil JSON object to satisfy NOT NULL constraint
    artifacts_json = data['artifacts_json'] || {}
    error_text = data['error_text']
    seconds_used = data['seconds_used'].to_i if data.key?('seconds_used')
    timeline = data['timeline'] if data.key?('timeline')
    clean_transcript = data['clean_transcript'] if data.key?('clean_transcript')

    if status.blank?
      return render json: { error: 'Missing status' }, status: :unprocessable_entity
    end

    just_completed = false
    ActiveRecord::Base.transaction do
      # Merge artifacts to preserve progressive fields like summary/progress
      merged_artifacts = (job.artifacts_json || {}).merge(artifacts_json)
      previous_status = job.status
      attrs = { status: status, output_uri: output_uri, artifacts_json: merged_artifacts, error_text: error_text }
      attrs[:timeline] = timeline if timeline.present?
      attrs[:clean_transcript] = clean_transcript if clean_transcript.present?
      job.update!(attrs)
      
      # Handle transcript review workflow - send email when transcript is ready
      if status == :awaiting_review && clean_transcript.present?
        begin
          transcript_url = "#{ENV['APP_BASE_URL']}/jobs/#{job.id}"
          UserMailer.transcript_ready(job, transcript_url).deliver_now
        rescue => e
          Rails.logger.error "Failed to send transcript ready email: #{e.message}"
        end
      end
      
      just_completed = (previous_status.to_s != 'done' && job.status.to_s == 'done' && job.output_uri.present?)
      # Only deduct credits when job is actually completed
      if just_completed && seconds_used.present? && seconds_used > 0
        # Deduct seconds from user's credits, but not below zero.
        user = job.user
        to_charge = seconds_used
        # Apply rerun discount if this job is a rerun
        if (job.respond_to?(:rerun_of_id) && job.rerun_of_id.present?) || (job.options_json.is_a?(Hash) && job.options_json['rerun'])
          factor = (ENV['RERUN_DISCOUNT_FACTOR'] || '0.5').to_f
          factor = 0.0 if factor.negative?
          factor = 1.0 if factor > 1.0
          to_charge = (seconds_used * factor).round
        end
        new_balance = [0, user.credits - to_charge].max
        user.update!(credits: new_balance)
      end
    end
    # Send ready email when a job transitions to done
    if just_completed
      begin
        # Determine remaining TTL up to 3 days if an expiry column exists
        remaining = 0
        if job.respond_to?(:expires_at) && job.expires_at.present?
          remaining = [job.expires_at - Time.current, 0].max.to_i
        end
        ttl = remaining.positive? ? remaining : 3.days.to_i
        download_url = GcsSigner.sign_download(job.output_uri, expires_in: ttl)
        UserMailer.job_ready(job, download_url, remaining).deliver_later
      rescue => _e
        # Avoid failing the callback due to mail errors
      end
    end
    render json: { message: 'updated' }
  end

  private

  def valid_signature?(body, signature, secret)
    # If no secret is configured, accept the callback (useful in development).
    return true if secret.blank?
    # If secret is present, require a signature header and validate it.
    return false if signature.blank?
    digest = OpenSSL::Digest::SHA256.new
    expected = OpenSSL::HMAC.hexdigest(digest, secret, body)
    ActiveSupport::SecurityUtils.secure_compare("sha256=" + expected, signature)
  end
end