class UserMailer < ApplicationMailer
  default from: ENV.fetch('MAIL_FROM', 'no-reply@example.com')

  # Sends a notification when a user's job is ready.
  # @param job [Job]
  # @param download_url [String] Signed HTTPS URL to the output file
  # @param expires_in_seconds [Integer] seconds until the link (and file) expires
  def job_ready(job, download_url, expires_in_seconds)
    @job = job
    @user = job.user
    @download_url = download_url
    @expires_in_seconds = expires_in_seconds
    mail(to: @user.email, subject: 'ScreenDub - Your video is ready')
  end

  # Sends a notification when a user's transcript is ready for review.
  # @param job [Job]
  # @param transcript_url [String] URL to review the transcript
  def transcript_ready(job, transcript_url)
    @job = job
    @user = job.user
    @transcript_url = transcript_url
    mail(to: @user.email, subject: 'ScreenDub - Your transcript is ready for review')
  end
end


