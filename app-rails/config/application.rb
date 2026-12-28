require_relative 'boot'

require 'rails/all'

# Require the gems listed in Gemfile, including any gems
# you've limited to :test, :development, or :production.
Bundler.require(*Rails.groups)

module VideoProcessor
  class Application < Rails::Application
    config.load_defaults 7.1

    # Use the PostgreSQL adapter for Active Storage in all environments.
    config.active_storage.service = :google

    # Make a job id available in logs for easier debugging.
    config.log_tags = [:request_id]

    # Route exceptions (404/500) through the router so we can render controller views
    config.exceptions_app = self.routes
  end
end