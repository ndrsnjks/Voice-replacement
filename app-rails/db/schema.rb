# This file is auto-generated from the current state of the database. Instead
# of editing this file, please use the migrations feature of Active Record to
# incrementally modify your database, and then regenerate this schema definition.
#
# This file is the source Rails uses to define your schema when running `bin/rails
# db:schema:load`. When creating a new database, `bin/rails db:schema:load` tends to
# be faster and is potentially less error prone than running all of your
# migrations from scratch. Old migrations may fail to apply correctly if those
# migrations use external dependencies or application code.
#
# It's strongly recommended that you check this file into your version control system.

ActiveRecord::Schema[7.1].define(version: 2025_08_24_000002) do
  # These are extensions that must be enabled in order to support this database
  enable_extension "plpgsql"

  create_table "jobs", force: :cascade do |t|
    t.bigint "user_id", null: false
    t.string "status", default: "queued", null: false
    t.string "phase", default: "full", null: false
    t.string "input_uri", null: false
    t.string "output_uri"
    t.jsonb "options_json", default: {}, null: false
    t.jsonb "artifacts_json", default: {}, null: false
    t.string "error_text"
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.datetime "expires_at", default: -> { "(CURRENT_TIMESTAMP + 'P3D'::interval)" }, null: false
    t.datetime "hidden_at"
    t.jsonb "timeline", default: {}, null: false
    t.text "clean_transcript"
    t.jsonb "edited_timeline"
    t.integer "rerun_of_id"
    t.index ["expires_at"], name: "index_jobs_on_expires_at"
    t.index ["hidden_at"], name: "index_jobs_on_hidden_at"
    t.index ["phase"], name: "index_jobs_on_phase"
    t.index ["rerun_of_id"], name: "index_jobs_on_rerun_of_id"
    t.index ["status"], name: "index_jobs_on_status"
    t.index ["user_id"], name: "index_jobs_on_user_id"
  end

  create_table "payments", force: :cascade do |t|
    t.bigint "user_id", null: false
    t.string "stripe_event_id", null: false
    t.integer "amount_cents", null: false
    t.integer "credits_granted", null: false
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["stripe_event_id"], name: "index_payments_on_stripe_event_id", unique: true
    t.index ["user_id"], name: "index_payments_on_user_id"
  end

  create_table "users", force: :cascade do |t|
    t.string "email", default: "", null: false
    t.string "encrypted_password", default: "", null: false
    t.string "reset_password_token"
    t.datetime "reset_password_sent_at"
    t.datetime "remember_created_at"
    t.string "name"
    t.integer "credits", default: 0, null: false
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.string "default_voice_accent"
    t.string "default_voice_gender"
    t.index ["email"], name: "index_users_on_email", unique: true
    t.index ["reset_password_token"], name: "index_users_on_reset_password_token", unique: true
  end

  add_foreign_key "jobs", "users"
  add_foreign_key "payments", "users"
end
