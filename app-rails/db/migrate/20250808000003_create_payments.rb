class CreatePayments < ActiveRecord::Migration[7.1]
  def change
    create_table :payments do |t|
      t.references :user, null: false, foreign_key: true
      t.string :stripe_event_id, null: false
      t.integer :amount_cents, null: false
      t.integer :credits_granted, null: false
      t.timestamps
    end

    add_index :payments, :stripe_event_id, unique: true
  end
end