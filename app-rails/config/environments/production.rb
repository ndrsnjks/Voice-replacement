Rails.application.configure do
  # Set host for URL generation
  app_base = ENV['APP_BASE_URL']
  if app_base.present?
    begin
      uri = URI(app_base)
      host = uri.host
      protocol = uri.scheme
      config.action_mailer.default_url_options = { host: host, protocol: protocol }
    rescue StandardError
      config.action_mailer.default_url_options = { host: app_base }
    end
  else
    config.action_mailer.default_url_options = { host: 'example.com', protocol: 'https' }
  end

  # SMTP via Brevo
  config.action_mailer.delivery_method = :smtp
  config.action_mailer.smtp_settings = {
    address: ENV['SMTP_ADDRESS'],
    port: Integer(ENV.fetch('SMTP_PORT', 587)),
    user_name: ENV['SMTP_USER'],
    password: ENV['SMTP_PASSWORD'],
    domain: ENV['SMTP_DOMAIN'],
    authentication: :login,
    enable_starttls_auto: true,
    open_timeout: 10,
    read_timeout: 10
  }

  # Absolute asset URLs in emails (for the logo)
  if ENV['APP_BASE_URL'].present?
    config.action_mailer.asset_host = ENV['APP_BASE_URL']
  end
end


