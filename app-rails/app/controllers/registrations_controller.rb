class RegistrationsController < Devise::RegistrationsController
  before_action :ensure_signups_allowed, only: [:create]

  protected

  # After successful sign-up, redirect once with a URL parameter used for Ads conversion
  def after_sign_up_path_for(resource)
    stored_location_for(resource) || '/?conv=signup'
  end

  # If confirmable is enabled, send inactive signups to the same place
  def after_inactive_sign_up_path_for(resource)
    '/?conv=signup'
  end

  private

  def ensure_signups_allowed
    # Toggle with ALLOW_SIGNUPS=1 in the environment. Defaults to disabled.
    allowed = ActiveModel::Type::Boolean.new.cast(ENV['ALLOW_SIGNUPS'])
    return if allowed

    respond_to do |format|
      format.html { redirect_to new_user_registration_path, alert: 'Signups are currently disabled.' }
      format.json { render json: { error: 'signups_disabled' }, status: :forbidden }
      format.any { head :forbidden }
    end
  end
end


