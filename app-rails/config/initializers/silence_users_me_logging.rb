# Silences Rails request logging for the lightweight polling endpoint
# `GET /users/me` in development, to keep logs readable.

if Rails.env.development?
  class SilenceUsersMeLogger
    def initialize(app)
      @app = app
    end

    def call(env)
      if env['PATH_INFO'] == '/users/me'
        Rails.logger.silence(Logger::INFO) { @app.call(env) }
      else
        @app.call(env)
      end
    end
  end

  Rails.application.config.middleware.insert_before Rails::Rack::Logger, SilenceUsersMeLogger
end


