class AddCleanTranscriptToJobs < ActiveRecord::Migration[7.1]
  def change
    add_column :jobs, :clean_transcript, :text
  end
end
