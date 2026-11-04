# frozen_string_literal: true

require "json"
require "open3"
require "rbconfig"
require "rubygems/package"
require "tmpdir"

production_root = File.expand_path("..", __dir__)
plugin_root = File.join(production_root, "plugins/openproject-mahabir-procurement")
gemspec_path = File.join(plugin_root, "openproject-mahabir-procurement.gemspec")

ruby_files = Dir[File.join(production_root, "**/*.{rb,gemspec}")]
ruby_files << File.join(production_root, "Gemfile.plugins")
ruby_files.each do |path|
  output, result = Open3.capture2e(RbConfig.ruby, "-c", path)
  abort "Ruby syntax failed for #{path}:\n#{output}" unless result.success?
end
puts "Ruby syntax: #{ruby_files.length} files passed"

spec = Gem::Specification.load(gemspec_path)
abort "Could not load gemspec" unless spec
frontend = JSON.parse(File.read(File.join(plugin_root, "package.json")))
abort "Gem/frontend names differ" unless frontend.fetch("name") == spec.name
abort "Gem/frontend versions differ" unless frontend.fetch("version") == spec.version.to_s
abort "Frontend package must be private" unless frontend.fetch("private")

required_files = %w[
  lib/open_project/mahabir_procurement.rb
  lib/open_project/mahabir_procurement/engine.rb
  lib/open_project/mahabir_procurement/version.rb
  frontend/module/main.ts
  package.json
  README.md
  CHANGELOG.md
  LICENSE.md
]
abort "Gem manifest misses required files" unless (required_files - spec.files).empty?
abort "OpenProject migrations are not allowed" unless Dir[File.join(plugin_root, "db/migrate/**/*")].empty?

Dir.chdir(plugin_root) do
  spec.files.each do |path|
    abort "Missing packaged file: #{path}" unless File.file?(path)
  end

  Dir.mktmpdir("mahabir-plugin-check-") do |directory|
    output_path = File.join(directory, "#{spec.full_name}.gem")
    Gem::Package.build(spec, false, false, output_path)
    Gem::Package.new(output_path).verify
    contents = Gem::Package.new(output_path).contents
    abort "Built gem misses required files" unless (required_files - contents).empty?
  end
end

puts "Metadata and gem packaging: passed"
puts "OpenProject boot and Angular compilation: not checked (host environment required)"
