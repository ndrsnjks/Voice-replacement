# This file tells Rack (and Puma) how to boot the Rails app
require_relative "config/environment"

run Rails.application
Rails.application.load_server


