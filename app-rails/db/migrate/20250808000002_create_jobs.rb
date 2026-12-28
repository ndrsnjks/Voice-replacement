class CreateJobs < ActiveRecord::Migration[7.1]
  def change
    create_table :jobs do |t|
      t.references :user, null: false, foreign_key: true
      t.string :status, null: false, default: 'queued'
      t.string :phase, null: false, default: 'full'
      t.string :input_uri, null: false
      t.string :output_uri
      t.jsonb :options_json, null: false, default: {}
      t.jsonb :artifacts_json, null: false, default: {}
      t.string :error_text
      t.timestamps
    end
    add_index :jobs, :status
    add_index :jobs, :phase
  end
end