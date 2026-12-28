module ApplicationHelper
  # Formats a timestamp into a human-friendly string following the requested rules:
  # - just now (<= 60 seconds)
  # - a few minutes ago (< 10 minutes)
  # - today, HH:MM
  # - yesterday, HH:MM
  # - DD.MM, HH:MM (same year)
  # - DD.MM.YY (if not current year)
  def human_time(datetime)
    return '' if datetime.nil?

    t = datetime.in_time_zone(Time.zone)
    now = Time.zone.now
    seconds_ago = (now - t).to_i

    return 'just now' if seconds_ago <= 60
    return 'a few minutes ago' if seconds_ago < 10 * 60

    if t.to_date == now.to_date
      return "today, #{t.strftime('%H:%M')}"
    end

    if t.to_date == (now.to_date - 1)
      return "yesterday, #{t.strftime('%H:%M')}"
    end

    if t.year == now.year
      return t.strftime('%d.%m, %H:%M')
    end

    t.strftime('%d.%m.%y')
  end

  # Build a Lemon Squeezy checkout URL (embed overlay) for the current user.
  # You can change LS_VARIANT_ID later without code changes.
  def lemon_checkout_url(user)
    variant = ENV['LS_VARIANT_ID']
    base = ENV['LS_CHECKOUT_BASE'].to_s
    return '#' if variant.blank? || base.blank?
    # Prefer explicit APP_BASE_URL; otherwise derive from the current request host to avoid
    # "Missing host to link to!" errors in environments without default_url_options[:host]
    app_base = ENV['APP_BASE_URL'].presence || (defined?(request) && request.respond_to?(:base_url) ? request.base_url : '')
    success = app_base.present? ? (app_base + '/?purchase=success') : '/?purchase=success'
    cancel = app_base.present? ? (app_base + '/') : '/'
    params = {
      'embed' => '1',
      'checkout[custom][user_id]' => user.id,
      'checkout[email]' => user.email,
      'checkout[success_url]' => success,
      'checkout[cancel_url]' => cancel
    }
    # Allow local testing of unpublished/draft variants
    if ENV['LS_PREVIEW'].to_s == '1'
      params['preview'] = '1'
    end
    query = Rack::Utils.build_query(params)
    # Lemon overlay expects a plain URL; also works in data-ls-checkout
    "#{base}/#{variant}?#{query}"
  end
end


