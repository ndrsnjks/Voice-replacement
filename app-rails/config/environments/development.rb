Rails.application.configure do
  # Allow any ngrok-free.app subdomain in development without hardcoding
  config.hosts << /.*\.ngrok-free\.app/

  # Action Mailer (Brevo) - dev default URL and SMTP via env when provided
  config.action_mailer.default_url_options = { host: 'localhost', port: 3000 }
  if ENV['SMTP_USER'].present? && ENV['SMTP_PASSWORD'].present?
    config.action_mailer.delivery_method = :smtp
    config.action_mailer.smtp_settings = {
      address: ENV.fetch('SMTP_ADDRESS', 'localhost'),
      port: Integer(ENV.fetch('SMTP_PORT', 587)),
      user_name: ENV['SMTP_USER'],
      password: ENV['SMTP_PASSWORD'],
      domain: ENV['SMTP_DOMAIN'].presence || 'localhost',
      authentication: :login,
      enable_starttls_auto: true,
      open_timeout: 10,
      read_timeout: 10
    }
  end

  # Ensure asset URLs in emails are absolute (e.g., logo). Use APP_BASE_URL if provided (ngrok in dev).
  if ENV['APP_BASE_URL'].present?
    config.action_mailer.asset_host = ENV['APP_BASE_URL']
  else
    config.action_mailer.asset_host = 'http://localhost:3000'
  end
end