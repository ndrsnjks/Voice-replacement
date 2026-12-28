# Load voice configuration into Rails.configuration.x.voices.
# If config/voices.rb is not auto-loaded by Rails, explicitly load it here.
begin
  config_rb = Rails.root.join('config', 'voices.rb')
  load config_rb if File.exist?(config_rb)
rescue StandardError
  # ignore – we'll fall back to empty mapping
end

Rails.application.config.x.voices = Rails.application.config.try(:voices) || {}
