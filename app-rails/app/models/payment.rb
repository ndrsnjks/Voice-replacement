class Payment < ApplicationRecord
  belongs_to :user

  validates :stripe_event_id, presence: true, uniqueness: true
  validates :credits_granted, numericality: { greater_than_or_equal_to: 0 }
end