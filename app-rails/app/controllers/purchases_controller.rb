class PurchasesController < ApplicationController
  # POST /purchase/checkout
  # Returns a Lemon Squeezy checkout URL (embed overlay) for the user.
  def create
    url = view_context.lemon_checkout_url(current_user)
    if url == '#'
      return redirect_to root_path, alert: 'Checkout not configured.'
    end
    redirect_to url, allow_other_host: true, status: :see_other
  end
end


