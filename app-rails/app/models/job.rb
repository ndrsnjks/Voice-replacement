class Job < ApplicationRecord
  belongs_to :user
  has_many :payments, dependent: :destroy

  enum status: {
    queued: 'queued',
    running: 'running',
    rendering: 'rendering',
    awaiting_review: 'awaiting_review',
    expired: 'expired',
    done: 'done',
    error: 'error'
  }, _suffix: true

  enum phase: {
    preprocess: 'preprocess',
    synthesize: 'synthesize',
    full: 'full',
    continue: 'continue',
    rerun: 'rerun'
  }, _suffix: true


  validates :input_uri, presence: true
  validates :status, presence: true

  scope :unexpired, -> { where('expires_at > ?', Time.current) }
  scope :visible, -> { where(hidden_at: nil) }
  scope :awaiting_review, -> { where(status: 'awaiting_review') }

  def self.permitted_attributes
    [:input_uri, :output_uri, :status, :error_text, :artifacts_json, :timeline, :clean_transcript, :edited_timeline, :rerun_of_id]
  end
end