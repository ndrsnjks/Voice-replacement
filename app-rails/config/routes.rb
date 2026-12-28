Rails.application.routes.draw do
  # Devise routes for user authentication.
  devise_for :users, controllers: { registrations: 'registrations', sessions: 'sessions' }

  # Stripe webhook endpoint removed; Lemon Squeezy is used now

  # Endpoint that the Cloud Run worker uses to update job status.  This is not
  # namespaced under an API namespace to keep the URL short.  Use HMAC
  # verification in the controller to ensure authenticity.
  post 'jobs/:id/callback', to: 'callbacks#update', as: :job_callback

  # Jobs resources – only create and show actions are exposed for the MVP.  The
  # create action decrements a credit and kicks off a Cloud Run job; show
  # returns the current status and a signed download URL if available.
  # Some environments exhibited format/constraint ambiguity, so we also
  # declare explicit routes for clarity.
  post '/jobs(.:format)', to: 'jobs#create'
  get  '/jobs/:id(.:format)', to: 'jobs#show'
  delete '/jobs/:id(.:format)', to: 'jobs#destroy'
  resources :jobs, only: [:create, :show] do
    member do
      # Transcript review functionality
      get :transcript, to: 'jobs#show_transcript'
      patch :transcript, to: 'jobs#update_transcript'
      post :continue, to: 'jobs#continue_processing'
      # Timeline edit for completed videos
      get :timeline, to: 'jobs#show_timeline'
      patch :timeline, to: 'jobs#update_timeline'
      post :rerun, to: 'jobs#rerun_from_timeline'
    end
  end

  # Endpoint that issues pre‑signed URLs for direct uploads.  Your frontend
  # should call this before uploading a file to GCS.
  post 'uploads/presign', to: 'uploads#presign'

  # Explicit roots for both authenticated and unauthenticated users
  devise_scope :user do
    authenticated :user do
      root to: 'jobs#index', as: :authenticated_root
    end
    unauthenticated do
      root to: 'jobs#index', as: :unauthenticated_root
    end
  end

  # Lightweight endpoints for user account
  get 'users/me', to: 'users#me'
  post 'users/update_preferences', to: 'users#update_preferences'

  # Create Stripe Checkout session for purchasing credits
  post 'purchase/checkout', to: 'purchases#create'
  # Lemon Squeezy webhook
  post 'lemonsqueezy/webhook', to: 'lemon_squeezy_webhooks#create'

  # Admin dashboard (unlinked, restricted to a single admin via controller)
  get 'admin', to: 'admin#index'

  # Static pages
  get 'robots.txt', to: 'static#robots'
  get 'sitemap.xml', to: 'static#sitemap'

  # Explicit error routes used by config.exceptions_app
  get '/404', to: 'application#not_found'
  get '/500', to: 'application#not_found'
  # Catch-all 404 route at the end (keep header via normal layout)
  match '*unmatched', to: 'application#not_found', via: :all
end