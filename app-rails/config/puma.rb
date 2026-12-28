max_threads_count = ENV.fetch("RAILS_MAX_THREADS", 5).to_i
min_threads_count = max_threads_count
threads min_threads_count, max_threads_count

port        ENV.fetch("PORT", 3000)
environment ENV.fetch("RAILS_ENV", "development")

# Allow puma to be restarted by `rails restart` command.
plugin :tmp_restart