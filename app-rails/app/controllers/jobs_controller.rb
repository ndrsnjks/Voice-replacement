class JobsController < ApplicationController
  before_action :authenticate_user!, except: [:index]
  before_action :set_job, only: [:show, :destroy, :show_transcript, :update_transcript, :continue_processing, :show_timeline, :update_timeline, :rerun_from_timeline]

  def index
    if user_signed_in?
      @jobs = current_user.jobs.visible.unexpired.order(created_at: :desc)
      @review_job = nil
      if params[:review_job_id].present?
        begin
          j = current_user.jobs.find_by(id: params[:review_job_id])
          @review_job = j if j && j.status == 'awaiting_review'
        rescue
          @review_job = nil
        end
      end
    else
      @jobs = []
      @review_job = nil
    end
  end

  def show
    respond_to do |format|
      format.html # renders the HTML view
      format.json do
        progress = 0
        if @job.respond_to?(:artifacts_json) && @job.artifacts_json.is_a?(Hash)
          progress = @job.artifacts_json['progress'].to_i rescue 0
        end

        output_url = nil
        if @job.output_uri.present?
          begin
            remaining = 0
            if @job.respond_to?(:expires_at) && @job.expires_at.present?
              remaining = [@job.expires_at - Time.current, 0].max.to_i
            end
            ttl = remaining.positive? ? remaining : 10.minutes.to_i
            output_url = GcsSigner.sign_download(@job.output_uri, expires_in: ttl)
          rescue => _e
            # If signing fails, keep output_url nil
          end
        end

        render json: { id: @job.id, status: @job.status, progress: progress, output_url: output_url, error_text: @job.error_text, clean_transcript: @job.clean_transcript, timeline: @job.timeline, edited_timeline: @job.try(:edited_timeline), input_uri: @job.input_uri, options: @job.options_json }
      end
    end
  end

  def create
    @job = current_user.jobs.build(input_uri: job_params[:input_uri])
    @job.status = 'queued'
    @job.phase = 'full' if @job.respond_to?(:phase)
    @job.expires_at = 3.days.from_now if @job.respond_to?(:expires_at)

    # Enrich options with resolved voice_id so worker doesn't fall back to default
    raw_opts = (job_params[:options] || {}).stringify_keys
    accent = (raw_opts['accent'].presence || current_user.try(:default_voice_accent).presence || 'american').to_s
    gender = (raw_opts['gender'].presence || current_user.try(:default_voice_gender).presence || 'male').to_s
    begin
      voice_id = VoiceConfig.voice_id(accent, gender)
    rescue
      voice_id = VoiceConfig.voice_id('american', 'male')
    end
    enriched = {
      'accent' => accent,
      'gender' => gender,
      'voice_id' => voice_id,
      'tts_provider' => (raw_opts['tts_provider'].presence || 'elevenlabs'),
      'speed' => (raw_opts['speed'].presence || '0.85')
    }
    # Preserve other client flags like check_transcript
    enriched['check_transcript'] = !!raw_opts['check_transcript'] if raw_opts.key?('check_transcript')
    @job.options_json = enriched

    if @job.save
      begin
        # Trigger worker unless explicitly skipped in local dev
        if ENV['SKIP_CLOUD_RUN'] == '1' || ENV['CLOUD_RUN_JOB_NAME_FULL'].blank?
          # Do not start worker; leave job queued so UI can show processing state
        else
          CloudRunClient.start_job(@job)
          @job.update!(status: 'running')
        end
      rescue => e
        @job.update(status: 'error', error_text: e.message)
      end

      render json: { id: @job.id, status: @job.status }, status: :created
    else
      render json: { error: 'Failed to create job', errors: @job.errors }, status: :unprocessable_entity
    end
  end

  def destroy
    @job.update(hidden_at: Time.current)
    respond_to do |format|
      format.json { head :no_content }
      format.html { redirect_to jobs_path, notice: 'Video removed from your list.' }
    end
  end

  def show_transcript
    if @job.status != 'awaiting_review'
      redirect_to jobs_path, alert: 'This job is not awaiting transcript review.'
      return
    end
  end

  def update_transcript
    if @job.status != 'awaiting_review'
      redirect_to jobs_path, alert: 'This job is not awaiting transcript review.'
      return
    end

    ok = @job.update(clean_transcript: params[:clean_transcript])
    respond_to do |format|
      format.json { render json: { ok: ok } }
      format.html do
        if ok
          redirect_to jobs_path, notice: 'Transcript updated successfully.'
        else
          redirect_to jobs_path, alert: 'Failed to update transcript.'
        end
      end
    end
  end

  def continue_processing
    if @job.status != 'awaiting_review'
      redirect_to jobs_path, alert: 'This job is not awaiting transcript review.'
      return
    end

    # Keep the same job record; mark phase and status accordingly
    @job.update!(phase: 'continue', status: 'running')
    
    # In development, optionally skip triggering Cloud Run
    if ENV['SKIP_CLOUD_RUN'] == '1' || ENV['CLOUD_RUN_JOB_NAME_FULL'].blank?
      return render json: { ok: true, message: 'Cloud Run skipped (dev mode)' }
    end

    # Trigger the Cloud Run job with continue phase
    begin
      # Temporarily set environment variable for clean transcript
      original_env = ENV['CLEAN_TRANSCRIPT']
      ENV['CLEAN_TRANSCRIPT'] = @job.clean_transcript

      CloudRunClient.start_job(@job)

      ENV['CLEAN_TRANSCRIPT'] = original_env
      
      return render json: { ok: true }
    rescue StandardError => e
      ENV['CLEAN_TRANSCRIPT'] = original_env if defined?(original_env)
      @job.update!(status: :error, error_text: e.message)
      render json: { ok: false, error: e.message }, status: :internal_server_error
    end
  end

  # Timeline edit overlay (HTML fallback; main UI is client-side overlay)
  def show_timeline
    unless @job.status == 'done' && @job.timeline.present?
      redirect_to jobs_path, alert: 'This job is not ready for timeline editing.'
      return
    end
  end

  # Persist edited timeline (draft) on the original job
  def update_timeline
    unless @job.status == 'done' && @job.timeline.present?
      return render json: { ok: false, error: 'Not editable' }, status: :unprocessable_entity
    end
    payload = params[:edited_timeline]
    return render json: { ok: false, error: 'Missing timeline' }, status: :unprocessable_entity if payload.blank?
    begin
      # Accept JSON object
      parsed = payload.is_a?(String) ? JSON.parse(payload) : payload
      @job.update!(edited_timeline: parsed)
      render json: { ok: true }
    rescue => e
      render json: { ok: false, error: e.message }, status: :unprocessable_entity
    end
  end

  # Create a new rerun job using edited_timeline, reusing original options
  def rerun_from_timeline
    unless @job.status == 'done' && (@job.edited_timeline.present? || @job.timeline.present?)
      return render json: { ok: false, error: 'No edited timeline available' }, status: :unprocessable_entity
    end

    # Server-side credit preflight for reruns (50% of original video duration by default)
    begin
      seconds = 0
      tl = @job.timeline || {}
      if tl.is_a?(Hash) && tl['video_duration_sec']
        seconds = tl['video_duration_sec'].to_f
      end
      if seconds > 0
        factor = (ENV['RERUN_DISCOUNT_FACTOR'] || '0.5').to_f
        factor = 0.0 if factor.negative?
        factor = 1.0 if factor > 1.0
        needed = (seconds * factor).ceil
        if current_user.credits < needed
          return render json: { ok: false, error: 'insufficient_credits', needed_credits: needed, current_credits: current_user.credits }, status: :payment_required
        end
      end
    rescue => _e
      # If any issue with reading duration, skip preflight and allow backend to proceed
    end

    base_options = @job.options_json || {}
    new_job = current_user.jobs.build(input_uri: @job.input_uri)
    new_job.status = 'queued'
    new_job.phase = 'rerun' if new_job.respond_to?(:phase)
    new_job.expires_at = 3.days.from_now if new_job.respond_to?(:expires_at)
    new_job.options_json = base_options.merge('rerun' => true)
    new_job.rerun_of_id = @job.id if new_job.respond_to?(:rerun_of_id)

    if new_job.save
      begin
        # Pass edited timeline via ENV for worker
        timeline_source = @job.edited_timeline.presence || @job.timeline
        original_env = ENV['EDITED_TIMELINE_JSON']
        ENV['EDITED_TIMELINE_JSON'] = timeline_source.to_json

        CloudRunClient.start_job(new_job)
        new_job.update!(status: 'running')

        ENV['EDITED_TIMELINE_JSON'] = original_env
        render json: { ok: true, id: new_job.id }, status: :ok
      rescue => e
        ENV['EDITED_TIMELINE_JSON'] = original_env if defined?(original_env)
        new_job.update(status: 'error', error_text: e.message)
        render json: { ok: false, error: e.message }, status: :internal_server_error
      end
    else
      render json: { ok: false, error: 'Failed to create rerun job' }, status: :unprocessable_entity
    end
  end

  private

  def set_job
    @job = current_user.jobs.find(params[:id])
  end

  def job_params
    params.require(:job).permit(:input_uri, options: [:accent, :gender, :check_transcript])
  end
end