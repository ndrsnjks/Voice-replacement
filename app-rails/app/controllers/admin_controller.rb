class AdminController < ApplicationController
  before_action :authenticate_user!
  before_action :require_admin!

  def index
    now = Time.zone.now
    @jobs_today  = Job.where(created_at: now.beginning_of_day..now.end_of_day).count
    @jobs_month  = Job.where(created_at: now.beginning_of_month..now.end_of_month).count
    @users_today = User.where(created_at: now.beginning_of_day..now.end_of_day).count
    @users_month = User.where(created_at: now.beginning_of_month..now.end_of_month).count

    @last_users = User.order(created_at: :desc).limit(20).select(:id, :email, :created_at)
    # Include users so we can show email without N+1; keep full objects for flexibility
    # Select computed credits charged from artifacts_json or seconds_used (approximation)
    @last_jobs  = Job
      .includes(:user)
      .order(created_at: :desc)
      .limit(20)

    # Jobs by status (today + month) and error rate
    @status_today = Job.where(created_at: now.beginning_of_day..now.end_of_day).group(:status).count
    @status_month = Job.where(created_at: now.beginning_of_month..now.end_of_month).group(:status).count
    total_today = @status_today.values.sum
    errors_today = @status_today['error'].to_i
    @error_rate_today = total_today > 0 ? (errors_today.to_f * 100.0 / total_today).round(1) : 0.0

    # Stuck jobs: not done/error and older than 1 hour
    @stuck_jobs = Job.where(status: %w[queued running awaiting_review]).where('created_at < ?', 1.hour.ago).order(created_at: :desc).limit(20)

    # Recent error and done jobs
    @recent_errors = Job.where(status: 'error').order(created_at: :desc).limit(20).select(:id, :error_text, :created_at)
    @recent_done   = Job.where(status: 'done').order(created_at: :desc).limit(20).select(:id, :output_uri, :created_at)

    # Payments summary (guard if table missing)
    if defined?(Payment) && ActiveRecord::Base.connection.data_source_exists?('payments')
      @credits_today = Payment.where(created_at: now.beginning_of_day..now.end_of_day).sum(:credits_granted)
      @credits_month = Payment.where(created_at: now.beginning_of_month..now.end_of_month).sum(:credits_granted)
      @recent_payments = Payment.order(created_at: :desc).limit(20).includes(:user)
    end

    # New users with zero jobs (onboarding drop-off)
    @zero_job_users_today = User.where(created_at: now.beginning_of_day..now.end_of_day)
                                .left_joins(:jobs).group('users.id')
                                .having('COUNT(jobs.id) = 0').count

    # Users credit overview: email, last purchase, last job, current credits
    begin
      @user_credit_rows = User
        .left_joins(:payments)
        .left_joins(:jobs)
        .select("users.id, users.email, users.credits, MAX(payments.created_at) AS last_purchase_at, MAX(jobs.created_at) AS last_job_at")
        .group('users.id')
        .order('users.created_at DESC')
    rescue => _e
      @user_credit_rows = []
    end
  end

  private

  def require_admin!
    # Only allow configured admin emails; respond 404 so the page stays hidden
    allowed = (ENV['ADMIN_EMAILS'].presence || ENV['ADMIN_EMAIL'].presence).to_s
               .split(',').map { |e| e.strip.downcase }
    user_email = current_user&.email.to_s.strip.downcase
    head :not_found if user_email.empty? || allowed.empty? || !allowed.include?(user_email)
  end
end


