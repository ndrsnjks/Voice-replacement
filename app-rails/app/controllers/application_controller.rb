class ApplicationController < ActionController::Base
  # Protect from CSRF attacks by raising an exception.  For API clients you
  # could use :null_session instead.
  protect_from_forgery with: :exception

  # Devise parameter config for registration pages
  before_action :configure_permitted_parameters, if: :devise_controller?

  # Public 404 renderer used by config.exceptions_app and the catch-all route
  def not_found
    respond_to do |format|
      format.html { render template: 'errors/not_found', status: :not_found }
      format.json { render json: { error: 'Not found' }, status: :not_found }
      format.any { render template: 'errors/not_found', status: :not_found }
    end
  end

  protected

  # Permit extra fields for user sign up.
  def configure_permitted_parameters
    devise_parameter_sanitizer.permit(:sign_up, keys: [:name])
  end

  # After sign out, send users to the public homepage instead of the Devise login.
  def after_sign_out_path_for(_resource_or_scope)
    root_path
  end

  # After sign in, always send users to the signed-in homepage (root).
  # This avoids redirects to prior AJAX endpoints like `/users/me` that
  # might have been requested before login.
  def after_sign_in_path_for(_resource)
    '/'
  end
end