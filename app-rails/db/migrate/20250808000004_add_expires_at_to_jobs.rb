class AddExpiresAtToJobs < ActiveRecord::Migration[7.1]
  def up
    add_column :jobs, :expires_at, :datetime, default: -> { "CURRENT_TIMESTAMP + interval '3 days'" }, null: false
    add_index :jobs, :expires_at
    # Backfill for existing rows where default may not apply
    execute <<~SQL
      UPDATE jobs SET expires_at = created_at + interval '3 days' WHERE expires_at IS NULL;
    SQL
  end

  def down
    remove_index :jobs, :expires_at
    remove_column :jobs, :expires_at
  end
end

