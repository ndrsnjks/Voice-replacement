class AddHiddenAtToJobs < ActiveRecord::Migration[7.1]
  def change
    add_column :jobs, :hidden_at, :datetime
    add_index :jobs, :hidden_at
  end
end


