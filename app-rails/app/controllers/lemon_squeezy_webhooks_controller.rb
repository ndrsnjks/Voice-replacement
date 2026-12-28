class LemonSqueezyWebhooksController < ActionController::API
  # POST /lemonsqueezy/webhook
  def create
    secret = ENV['LS_WEBHOOK_SECRET']
    signature = request.headers['X-Signature']
    body = request.body.read
    unless valid_signature?(body, signature, secret)
      return render json: { error: 'invalid signature' }, status: :unauthorized
    end

    data = JSON.parse(body) rescue {}
    event = data['meta'] && data['meta']['event_name']
    payload = data['data'] && data['data']['attributes']
    custom = (payload && payload['custom']) || {}
    user_id = custom['user_id']
    # Lemon Squeezy may send custom data under meta.custom_data
    if user_id.blank? && data['meta'] && data['meta']['custom_data']
      user_id = data['meta']['custom_data']['user_id']
    end
    user_id = user_id.to_i if user_id

    return render json: { ok: true } unless event && user_id

    user = User.find_by(id: user_id)
    return render json: { ok: true } unless user

    case event
    when 'order_created'
      # First try mapping by variant id (preferred with fixed credit packs)
      variant_small_id  = ENV['LS_VARIANT_SMALL_ID'].to_i
      variant_medium_id = ENV['LS_VARIANT_MEDIUM_ID'].to_i
      variant_large_id  = ENV['LS_VARIANT_LARGE_ID'].to_i

      variant_id = nil
      if payload && payload['first_order_item'] && payload['first_order_item']['variant_id']
        variant_id = payload['first_order_item']['variant_id'].to_i
      end

      credits = nil
      if variant_id && variant_id > 0
        credits = case variant_id
                  when variant_small_id then 300
                  when variant_medium_id then 1800
                  when variant_large_id then 6000
                  else nil
                  end
      end

      # Fallback: quantity * per-unit mapping ONLY if explicitly enabled.
      if credits.nil? && ENV['LS_ENABLE_QUANTITY_MODE'].to_s == '1'
        default_credits = (ENV['LS_DEFAULT_CREDITS'] || '600').to_i
        per_unit = (ENV['LS_CREDITS_PER_UNIT'] || default_credits).to_i
        units = 1

        if data['included'].is_a?(Array)
          item = data['included'].find { |inc| inc['type'] == 'order-items' }
          if item && item['attributes']
            units = (item['attributes']['quantity'] || units).to_i
          end
        elsif payload && payload['first_order_item']
          units = (payload['first_order_item']['quantity'] || units).to_i
        end
        credits = per_unit > 0 ? (units * per_unit) : default_credits
      end

      # If still nil, do not grant credits to avoid accidental over-crediting.
      credits ||= 0

      Payment.create!(
        user: user,
        stripe_event_id: (data['data'] && data['data']['id']).to_s,
        amount_cents: ((payload['total'] || 0).to_i),
        credits_granted: credits
      )
      user.update!(credits: user.credits.to_i + credits) if credits > 0
    end

    render json: { ok: true }
  end

  private

  def valid_signature?(body, signature, secret)
    return true if secret.blank? # allow in test
    return false if signature.blank?
    digest = OpenSSL::Digest::SHA256.new
    expected = OpenSSL::HMAC.hexdigest(digest, secret, body)
    ActiveSupport::SecurityUtils.secure_compare(expected, signature)
  end
end


