class StaticController < ApplicationController

  # Robots.txt served dynamically based on ALLOW_INDEX
  def robots
    allow = ActiveModel::Type::Boolean.new.cast(ENV['ALLOW_INDEX'])
    if allow
      base = (ENV['PUBLIC_BASE_URL'].presence || request.base_url).to_s.chomp('/')
      body = "User-agent: *\nAllow: /\nSitemap: #{base}/sitemap.xml\n"
    else
      body = "User-agent: *\nDisallow: /\n"
    end
    render plain: body, content_type: 'text/plain'
  end

  # Simple sitemap.xml covering main public pages
  def sitemap
    base = (ENV['PUBLIC_BASE_URL'].presence || request.base_url).to_s.chomp('/')
    urls = [
      { loc: '/', priority: '0.8' }
    ]
    today = Date.today.iso8601
    xml = [
      '<?xml version="1.0" encoding="UTF-8"?>',
      '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    ]
    urls.each do |u|
      xml << '<url>'
      xml << "<loc>#{ERB::Util.html_escape(base + u[:loc])}</loc>"
      xml << "<lastmod>#{today}</lastmod>"
      xml << '</url>'
    end
    xml << '</urlset>'
    render plain: xml.join, content_type: 'application/xml'
  end

end


