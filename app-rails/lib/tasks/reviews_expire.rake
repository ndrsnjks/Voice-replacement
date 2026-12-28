namespace :reviews do
  desc 'Expire transcript reviews older than 24h and charge 25% credits'
  task expire: :environment do
    threshold = 24.hours.ago
    count_checked = 0
    count_expired = 0

    Job.where(status: 'awaiting_review').where('created_at < ?', threshold).find_each(batch_size: 100) do |job|
      count_checked += 1
      artifacts = job.artifacts_json.is_a?(Hash) ? job.artifacts_json : {}
      # Idempotency: skip if already marked charged
      next if artifacts['review_expired_charged'] == true

      vlen = artifacts['video_duration_sec'].to_f
      if vlen <= 0
        Rails.logger.warn("[reviews:expire] job=#{job.id} missing video_duration_sec; skipping")
        next
      end

      seconds_used = vlen.to_i
      factor = (ENV['REVIEW_EXPIRED_CHARGE_FACTOR'] || '0.25').to_f
      factor = 0.0 if factor.negative?
      factor = 1.0 if factor > 1.0
      to_charge = (seconds_used * factor).round

      Job.transaction do
        user = job.user
        if user.nil?
          Rails.logger.warn("[reviews:expire] job=#{job.id} has no user; skipping")
          next
        end

        new_balance = [0, user.credits.to_i - to_charge].max
        user.update!(credits: new_balance)

        artifacts['review_expired_charged'] = true
        job.update!(status: 'expired', error_text: 'Transcript review expired (25% credits charged)', artifacts_json: artifacts)
        count_expired += 1
      end
    end

    puts({ checked: count_checked, expired: count_expired }.inspect)
  end
end


