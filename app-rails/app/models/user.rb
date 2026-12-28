class User < ApplicationRecord
  # Include default devise modules.  Others available are:
  # :confirmable, :lockable, :timeoutable, :trackable, :omniauthable
  devise :database_authenticatable, :registerable,
         :recoverable, :rememberable, :validatable

  has_many :jobs, dependent: :destroy
  has_many :payments, dependent: :nullify

  # Default new-user credits are taken from ENV['WELCOME_CREDITS'] (fallback 0)
  attribute :credits, :integer, default: -> { (ENV['WELCOME_CREDITS'] || 0).to_i }
end