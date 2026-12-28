class AddDefaultVoiceToUsers < ActiveRecord::Migration[7.1]
  def change
    add_column :users, :default_voice_accent, :string
    add_column :users, :default_voice_gender, :string
  end
end


