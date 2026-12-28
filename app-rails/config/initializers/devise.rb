# frozen_string_literal: true

Devise.setup do |config|
  # The secret key used by Devise.  Devise uses this key to generate
  # random tokens.  Changing this key will render invalid all existing
  # confirmation, reset password and unlock tokens in the database.  You can
  # use `rails secret` to generate a secure secret key.  Make sure the
  # secret is at least 30 characters and all random, no regular words or you
  # risk dictionary attacks.
  config.secret_key = ENV['DEVISE_SECRET_KEY'] if Rails.env.production?

  # ==> Mailer Configuration
  # Configure the e-mail address which will be shown in DeviseMailer.
  config.mailer_sender = ENV.fetch('MAIL_FROM', 'no-reply@example.com')

  # Skip sending confirmation emails by default.  You can enable
  # :confirmable in the User model to require email confirmation.
  # config.reconfirmable = true

  # If using OmniAuth, you may want to enable this flag to log the user out
  # through any of the providers before adding them into the session.
  # config.skip_session_storage = [:http_auth, :params_auth]

  # ==> ORM configuration
  require 'devise/orm/active_record'
end