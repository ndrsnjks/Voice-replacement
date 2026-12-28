class SessionsController < Devise::SessionsController
  # Always send users to the signed-in homepage
  def after_sign_in_path_for(_resource)
    '/'
  end

  # After sign out, also send users to the public homepage
  def after_sign_out_path_for(_resource_or_scope)
    '/'
  end
end


