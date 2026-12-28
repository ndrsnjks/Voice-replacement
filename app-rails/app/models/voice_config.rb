class VoiceConfig
  def self.voice_id(accent, gender)
    voices = Rails.configuration.x.voices || {}
    voices.dig(accent, gender) || voices.dig('american', 'male') # fallback to default
  end

  def self.accents
    (Rails.configuration.x.voices || {}).keys
  end

  def self.genders
    ['male', 'female']
  end

  def self.valid_combination?(accent, gender)
    (Rails.configuration.x.voices || {}).dig(accent, gender).present?
  end
end
