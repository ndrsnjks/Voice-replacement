class AddRerunFieldsToJobs < ActiveRecord::Migration[7.0]
  def change
    add_column :jobs, :edited_timeline, :jsonb, null: true, default: nil
    add_column :jobs, :rerun_of_id, :integer, null: true
    add_index :jobs, :rerun_of_id
  end
end


