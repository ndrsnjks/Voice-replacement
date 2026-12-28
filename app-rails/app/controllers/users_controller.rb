class UsersController < ApplicationController
  # GET /users/me.json
  # Returns current credits and saved default voice preferences
  def me
    render json: {
      credits: current_user.credits,
      default_voice_accent: current_user.default_voice_accent,
      default_voice_gender: current_user.default_voice_gender
    }
  end

  # POST /users/update_preferences
  # Accepts JSON body: { default_voice_accent, default_voice_gender }
  def update_preferences
    accent = params[:default_voice_accent].to_s.presence
    gender = params[:default_voice_gender].to_s.presence
    if accent.present? && gender.present? && VoiceConfig.valid_combination?(accent, gender)
      current_user.update!(default_voice_accent: accent, default_voice_gender: gender)
      render json: { success: true }
    else
      render json: { success: false, error: 'Invalid voice combination' }, status: :unprocessable_entity
    end
  end
end
