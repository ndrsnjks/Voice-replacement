Rails.application.configure do
  config.voices = {
    'american' => {
      'male' => ENV['VOICE_AMERICAN_MALE_ID'],
      'female' => ENV['VOICE_AMERICAN_FEMALE_ID']
    },
    'british' => {
      'male' => ENV['VOICE_BRITISH_MALE_ID'],
      'female' => ENV['VOICE_BRITISH_FEMALE_ID']
    }
  }
end
